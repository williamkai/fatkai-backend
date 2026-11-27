import os
import re
import time
import unicodedata
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import anyio
from anyio import to_thread
from fastapi import UploadFile
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BusinessError, FileStorageError, NotFoundError
from app.database.postgres import AsyncSessionLocal
from app.features.file.constants import ORIGINAL_FILENAME_MAX_LENGTH
from app.features.file.models import FileResource
from app.features.file.repositories import FileResourceRepository
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.utils.media_sniff import sniff_media_mime
from app.shared.constants import ALLOWED_IMAGE_TYPES, ALLOWED_MEDIA_TYPES, ALLOWED_VIDEO_TYPES, FilePurpose

UPLOAD_DIR = settings.UPLOAD_DIR
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_VIDEO_SIZE = 200 * 1024 * 1024  # 200 MB
# 圖片轉換原圖專用上限：worker 會先縮到長邊 256～1024 px 才轉換，大檔不會提升畫質，
# 放寬只是讓手機高畫素原圖不必先壓縮；一般上傳（筆記、代表圖等）仍用 MAX_IMAGE_SIZE
MAX_IMAGE_TRANSFORM_SOURCE_SIZE = 50 * 1024 * 1024  # 50 MB

# 讀檔頭用；只要足夠涵蓋所有 magic bytes 判定，其餘內容不必先進記憶體
_SNIFF_CHUNK_SIZE = 64 * 1024
# 串流落檔的每塊大小
_STREAM_CHUNK_SIZE = 1024 * 1024

# 從 content-type 取得副檔名，不信任 client 提供的 filename（防止 .html 等繞過）
_CONTENT_TYPE_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
}

# 背景 worker 產出檔名：與上傳相同的 uuid4 hex 命名，只允許靜態圖片副檔名
_GENERATED_FILENAME_PATTERN = re.compile(r"[0-9a-f]{32}\.(?:jpg|png|webp)")

# 掃描殘留檔用：只處理 worker 的 .webp 輸出與其被強制終止時遺留的隱藏暫存檔（見 workers/image_toon/pipeline.py）
_SWEEP_OUTPUT_PATTERN = re.compile(r"[0-9a-f]{32}\.webp")
_SWEEP_TEMP_PATTERN = re.compile(r"\.[0-9a-f]{32}\.webp\.[0-9a-f]{32}\.tmp")
_SWEEP_QUERY_CHUNK_SIZE = 500

# client 用這些型別表示「我不知道這是什麼」，不算宣告，因此不與 sniff 結果比對
_GENERIC_CONTENT_TYPES: frozenset[str] = frozenset({"application/octet-stream", "binary/octet-stream"})


@dataclass(frozen=True, slots=True)
class FileDeletionResult:
    """DB 刪除筆數，以及 commit 後磁碟刪除失敗、需人工清理的 URL。"""

    deleted_count: int
    failed_urls: list[str]


@dataclass(frozen=True, slots=True)
class _StoredFile:
    url: str
    filename: str
    file_type: str


@dataclass(frozen=True, slots=True)
class _UploadPolicy:
    """單次上傳可接受的型別與對應的拒絕訊息。

    各功能的代表圖沿用 IMAGE_ONLY，只有 Admin 素材庫允許影片，
    否則一張食物代表圖會可以被塞進兩百 MB 的影片。
    """

    allowed_types: frozenset[str]
    reject_message: str
    max_image_size: int = MAX_IMAGE_SIZE


_IMAGE_ONLY_POLICY = _UploadPolicy(
    allowed_types=ALLOWED_IMAGE_TYPES,
    reject_message="檔案內容不是有效的圖片格式",
)
IMAGE_TRANSFORM_SOURCE_POLICY = _UploadPolicy(
    allowed_types=ALLOWED_IMAGE_TYPES,
    reject_message="檔案內容不是有效的圖片格式",
    max_image_size=MAX_IMAGE_TRANSFORM_SOURCE_SIZE,
)
_MEDIA_LIBRARY_POLICY = _UploadPolicy(
    allowed_types=ALLOWED_MEDIA_TYPES,
    reject_message="檔案內容不是支援的格式（圖片：JPG/PNG/GIF/WebP/AVIF；影片：MP4/WebM）",
)


def _max_size_for(mime: str, policy: _UploadPolicy) -> int:
    """依實際判定出的型別取大小上限；影片與圖片共用單一上限並不合理。"""
    return MAX_VIDEO_SIZE if mime in ALLOWED_VIDEO_TYPES else policy.max_image_size


class FileService:
    def __init__(self, session: AsyncSession, file_resource_repo: FileResourceRepository) -> None:
        self.session = session
        self.file_resource_repo = file_resource_repo

    async def upload_file(self, user_id: int, file: UploadFile) -> FileUploadResponse:
        """處理檔案上傳並寫入資料庫"""
        file_obj = await self._upload_file_uncommitted(user_id=user_id, file=file)
        await self.commit_or_cleanup(file_obj.id, file_obj.url)
        return FileUploadResponse.model_validate(file_obj)

    async def upload_library_file(self, user_id: int, file: UploadFile) -> FileResource:
        """素材庫上傳：額外接受影片，並以 purpose=library 寫入，使其永不被孤兒清除。"""
        file_obj = await self._upload_file_uncommitted(
            user_id=user_id,
            file=file,
            purpose=FilePurpose.LIBRARY,
            policy=_MEDIA_LIBRARY_POLICY,
        )
        await self.commit_or_cleanup(file_obj.id, file_obj.url)
        return file_obj

    async def commit_or_cleanup(self, file_id: int, expected_url: str) -> None:
        """commit 目前 session；任何例外（含 CancelledError）都不能被略過清理判斷。

        commit 被取消時結果不確定：用獨立連線 shielded 重新確認該 FileResource 的 url 是否等於
        expected_url。相符代表這次交易其實已落地，不可刪除有效檔；不符（含 row 不存在）才清理磁碟。
        確認查詢本身失敗時狀態未知，保守保留檔案，並讓原始 commit／取消錯誤繼續傳播。
        """
        try:
            await self.session.commit()
        except BaseException:
            with anyio.CancelScope(shield=True):
                if await self._commit_definitely_missing(file_id, expected_url):
                    await self._cleanup_urls_best_effort([expected_url], operation="commit_cancelled")
            raise

    async def update_purpose(self, record: FileResource, purpose: FilePurpose) -> FileResource:
        """更新檔案用途並 commit。只改欄位不動磁碟檔，因此不需要上傳那套落檔補償。"""
        await self.file_resource_repo.update_instance(record, {"purpose": purpose})
        await self.session.commit()
        return record

    async def get_file_by_id_for_update(self, file_id: int) -> FileResource:
        """鎖定指定檔案；供跨Feature write Use Case組合圖片生命週期。"""
        record = await self.file_resource_repo.get_by_id_for_update(file_id)
        if not record:
            raise NotFoundError(message="找不到該圖片檔案")
        return record

    async def get_referenceable_file_for_update(self, user_id: int, file_id: int) -> FileResource:
        """
        鎖定 user_id 可引用的檔案：自己上傳的檔案，或 Admin 的素材庫資產（purpose=library）。
        他人的一般附件與不存在的 id 一律回相同 404，避免以 id 探測他人檔案。
        """
        record = await self.file_resource_repo.get_by_id_for_update(file_id)
        if not record or (record.user_id != user_id and record.purpose != FilePurpose.LIBRARY):
            raise NotFoundError(message="找不到該圖片檔案")
        return record

    async def get_referenceable_images_for_update(self, user_id: int, file_ids: list[int]) -> list[FileResource]:
        """
        批次鎖定 user_id 可引用的圖片（規則同 get_referenceable_file_for_update），供一次引用多張圖的功能使用。
        任何一個 id 不存在或不可引用都回相同 404；非圖片檔（例如素材庫影片）則拒絕。
        """
        unique_ids = sorted(set(file_ids))
        records = await self.file_resource_repo.get_by_ids_for_update(unique_ids)
        allowed = [r for r in records if r.user_id == user_id or r.purpose == FilePurpose.LIBRARY]
        if len(allowed) != len(unique_ids):
            raise NotFoundError(message="找不到該圖片檔案")
        if any(not (record.file_type or "").startswith("image/") for record in allowed):
            raise BusinessError(message="只能選用圖片檔")
        return allowed

    async def cleanup_uncommitted_files(self, urls: list[str]) -> None:
        """補償未commit檔案；清理失敗不得遮蔽原交易錯誤。"""
        await self._cleanup_urls_best_effort(urls, operation="uncommitted_file")

    async def register_generated_image_uncommitted(self, user_id: int, filename: str) -> FileResource:
        """把背景 worker 已寫入 uploads 的圖片登記為 FileResource，只 flush 不 commit。

        worker 不連資料庫，只回報檔名；此處重新驗證檔名格式、實際檔頭型別與大小，不信任 worker 回報。
        """
        file_path = self._generated_file_path(filename)
        try:
            async with await anyio.open_file(file_path, "rb") as file_handle:
                head = await file_handle.read(_SNIFF_CHUNK_SIZE)
            size = (await anyio.Path(file_path).stat()).st_size
        except FileNotFoundError as exc:
            raise NotFoundError(message="找不到 worker 產生的圖片檔案") from exc
        except OSError as exc:
            raise FileStorageError() from exc
        detected_mime = sniff_media_mime(head)
        if (
            detected_mime is None
            or detected_mime not in ALLOWED_IMAGE_TYPES
            or _CONTENT_TYPE_EXT[detected_mime] != file_path.suffix
        ):
            raise BusinessError(message="worker 產生的檔案不是有效的圖片格式")
        if size > MAX_IMAGE_SIZE:
            raise BusinessError(message="worker 產生的圖片超過大小限制")
        return await self.file_resource_repo.create(
            {
                "user_id": user_id,
                "url": f"{settings.API_V1_STR}/files/public/{filename}",
                "filename": filename,
                "file_type": detected_mime,
                "purpose": FilePurpose.ATTACHMENT,
            }
        )

    async def discard_generated_file(self, filename: str) -> None:
        """盡力刪除未被登記使用的 worker 產出檔；檔名格式不符時不動任何檔案。"""
        if not _GENERATED_FILENAME_PATTERN.fullmatch(filename):
            logger.bind(operation="discard_generated").warning("略過格式不符的 worker 產出檔名")
            return
        await self._cleanup_path_best_effort(UPLOAD_DIR / filename, operation="discard_generated")

    async def discard_unregistered_generated_file(self, filename: str) -> None:
        """丟棄遲到結果；已登記的圖片可能在 Job 刪除後仍被其他內容引用，必須保留。"""
        if not _GENERATED_FILENAME_PATTERN.fullmatch(filename):
            return
        url = f"{settings.API_V1_STR}/files/public/{filename}"
        if url not in await self.file_resource_repo.list_existing_urls([url]):
            await self.discard_generated_file(filename)

    async def purge_unregistered_generated_files(self, min_age_seconds: float) -> int:
        """清除超過保留時間、資料庫沒有 FileResource 的 worker 產出檔與遺留暫存檔，回傳刪除筆數。

        API 或 worker 在「檔案已寫出」到「FileResource 已 commit」之間失敗、被取消或被強制終止時，
        磁碟會留下沒有任何記錄指向的檔案，也不在 orphan purge 範圍內（它只看有記錄的檔案）；
        保留時間需遠大於 Job 處理逾時，避免刪到剛寫出、尚未登記的檔案。
        """
        cutoff = time.time() - min_age_seconds
        candidates, stale_temps = await to_thread.run_sync(self._scan_old_worker_files, cutoff)
        removed = 0
        for name in stale_temps:
            await self._cleanup_path_best_effort(UPLOAD_DIR / name, operation="purge_stale_worker_temp")
            removed += 1
        for start in range(0, len(candidates), _SWEEP_QUERY_CHUNK_SIZE):
            chunk = candidates[start : start + _SWEEP_QUERY_CHUNK_SIZE]
            urls = {f"{settings.API_V1_STR}/files/public/{name}": name for name in chunk}
            registered = await self.file_resource_repo.list_existing_urls(list(urls))
            for url, name in urls.items():
                if url not in registered:
                    await self._cleanup_path_best_effort(UPLOAD_DIR / name, operation="purge_unregistered_generated")
                    removed += 1
        return removed

    async def get_owned_files_by_urls_for_update(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依ID升冪鎖定指定使用者上傳且URL符合的一般附件（不含素材庫資產）。"""
        if not urls:
            return []
        return await self.file_resource_repo.get_by_user_and_urls_for_update(user_id=user_id, urls=urls)

    async def delete_file_records(self, records: list[FileResource]) -> FileDeletionResult:
        """刪除已確認可清的檔案記錄（DB + 磁碟）。呼叫端須已完成綁定檢查。"""
        if not records:
            return FileDeletionResult(deleted_count=0, failed_urls=[])
        disk_urls = [r.url for r in records]
        count = await self.file_resource_repo.delete_by_ids([r.id for r in records])
        await self.session.commit()
        failed_urls = await self.delete_from_disk(disk_urls)
        return FileDeletionResult(deleted_count=count, failed_urls=failed_urls)

    async def delete_from_disk(self, urls: list[str]) -> list[str]:
        """
        在 commit 後依 URL 盡力刪除磁碟檔案，回傳刪除失敗的 URL。
        DB 已 commit，單一檔案失敗不中止其他檔案、也不拋錯；殘檔記 warning log 供人工清理。
        """
        failed_urls: list[str] = []
        for url in urls:
            filename = url.rsplit("/", 1)[-1]
            try:
                with suppress(FileNotFoundError):
                    await anyio.Path(UPLOAD_DIR / filename).unlink()
            except OSError as error:
                logger.bind(
                    operation="delete_from_disk",
                    filename=filename,
                    fs_exception=type(error).__name__,
                ).warning("DB 已刪除但磁碟檔案刪除失敗，需人工清理")
                failed_urls.append(url)
        return failed_urls

    def get_local_file_path(self, filename: str) -> Path:
        """取得本地實體檔案路徑 (供下載/讀取 API 使用)"""
        # 防止路徑穿越：禁止任何包含路徑分隔符或 '..' 的輸入
        # 由於上傳端實際檔名是 uuid + 副檔名，理論上永遠是「單一檔名」而非路徑。
        normalized = filename.replace("\\", "/")
        if not normalized or normalized in {".", ".."} or "/" in normalized:
            raise NotFoundError(message="找不到該圖片檔案")

        candidate_path = UPLOAD_DIR / normalized

        # 進一步用 resolve 與 parent 檢查，確保最終落點仍在 upload 目錄內
        try:
            resolved_upload_dir = UPLOAD_DIR.resolve()
            resolved_candidate = candidate_path.resolve()
        except (ValueError, OSError) as exc:
            raise NotFoundError(message="找不到該圖片檔案") from exc
        if resolved_candidate != resolved_upload_dir and resolved_upload_dir not in resolved_candidate.parents:
            raise NotFoundError(message="找不到該圖片檔案")

        if not candidate_path.exists():
            raise NotFoundError(message="找不到該圖片檔案")

        return candidate_path

    async def _upload_file_uncommitted(
        self,
        user_id: int,
        file: UploadFile,
        *,
        purpose: FilePurpose = FilePurpose.ATTACHMENT,
        policy: _UploadPolicy = _IMAGE_ONLY_POLICY,
    ) -> FileResource:
        """驗證並寫入檔案與 FileResource，只 flush 不 commit。"""
        stored = await self._store_upload(file, policy)
        file_data = {
            "user_id": user_id,
            "url": stored.url,
            "filename": stored.filename,
            "file_type": stored.file_type,
            "purpose": purpose,
        }
        try:
            return await self.file_resource_repo.create(file_data)
        except BaseException:
            await self._cleanup_urls_best_effort([stored.url], operation="upload_create")
            raise

    async def _replace_file_uncommitted(self, record: FileResource, file: UploadFile) -> str:
        """保留 FileResource ID 並替換實體圖片，只 flush 不 commit；回傳舊 URL。"""
        stored = await self._store_upload(file, _IMAGE_ONLY_POLICY)
        previous_url = record.url
        try:
            await self.file_resource_repo.update_instance(
                record,
                {"url": stored.url, "filename": stored.filename, "file_type": stored.file_type},
            )
        except BaseException:
            await self._cleanup_urls_best_effort([stored.url], operation="file_replace")
            raise
        return previous_url

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _scan_old_worker_files(cutoff: float) -> tuple[list[str], list[str]]:
        """同步掃描 uploads（在 thread 執行）：回傳 (超過 cutoff 的候選輸出檔名, 超過 cutoff 的遺留暫存檔名)。"""
        candidates: list[str] = []
        temps: list[str] = []
        with os.scandir(UPLOAD_DIR) as entries:
            for entry in entries:
                if not entry.is_file(follow_symlinks=False) or entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                    continue
                if _SWEEP_OUTPUT_PATTERN.fullmatch(entry.name):
                    candidates.append(entry.name)
                elif _SWEEP_TEMP_PATTERN.fullmatch(entry.name):
                    temps.append(entry.name)
        return candidates, temps

    @staticmethod
    def _generated_file_path(filename: str) -> Path:
        """驗證 worker 產出檔名為「32 位 hex + 圖片副檔名」的單一檔名，杜絕路徑穿越。"""
        if not _GENERATED_FILENAME_PATTERN.fullmatch(filename):
            raise BusinessError(message="worker 回報的檔名格式不正確")
        return UPLOAD_DIR / filename

    async def _store_upload(self, file: UploadFile, policy: _UploadPolicy) -> _StoredFile:
        """驗證媒體檔並以新 UUID 串流寫入磁碟。

        只先讀檔頭做型別判定，確認合法後才開始落檔，避免為了量大小把整支影片讀進記憶體。
        """
        original_filename = self._validate_original_filename(file.filename)
        self._ensure_upload_dir()
        head = await self._read_chunk(file, _SNIFF_CHUNK_SIZE)
        detected_mime = sniff_media_mime(head)
        if detected_mime is None or detected_mime not in policy.allowed_types:
            raise BusinessError(message=policy.reject_message)
        self._ensure_declared_type_matches(file.content_type, detected_mime)
        unique_filename = f"{uuid.uuid4().hex}{_CONTENT_TYPE_EXT[detected_mime]}"
        await self._write_stream(
            UPLOAD_DIR / unique_filename,
            file=file,
            head=head,
            max_size=_max_size_for(detected_mime, policy),
        )
        url = f"{settings.API_V1_STR}/files/public/{unique_filename}"
        return _StoredFile(url=url, filename=original_filename, file_type=detected_mime)

    @staticmethod
    def _ensure_declared_type_matches(declared: str | None, detected: str) -> None:
        """宣告型別與實際檔頭不符即拒絕。

        `application/octet-stream` 代表 client 根本沒表態（部分瀏覽器與 OS 傳影片時就是這樣），
        這不算「不一致」，實際型別一律以檔頭 sniff 的結果為準。
        """
        if not declared or declared in _GENERIC_CONTENT_TYPES:
            return
        if declared != detected:
            raise BusinessError(message="檔案內容與宣告的格式不一致")

    @staticmethod
    def _validate_original_filename(filename: str | None) -> str:
        if not filename or not filename.strip():
            raise BusinessError(message="無效的檔案，缺少檔案名稱")
        if len(filename) > ORIGINAL_FILENAME_MAX_LENGTH:
            raise BusinessError(message=f"檔案名稱不可超過{ORIGINAL_FILENAME_MAX_LENGTH}字元")
        if any(unicodedata.category(char) == "Cc" for char in filename):
            raise BusinessError(message="檔案名稱不可包含控制字元")
        return filename

    @staticmethod
    def _ensure_upload_dir() -> None:
        """確保上傳目錄存在（lazy 建立，避免 import 副作用）"""
        try:
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FileStorageError() from exc

    @staticmethod
    async def _read_chunk(file: UploadFile, size: int) -> bytes:
        """讀取一塊上傳內容；讀取失敗轉為典型化的儲存錯誤。"""
        try:
            return await file.read(size)
        except OSError as exc:
            raise FileStorageError() from exc

    @staticmethod
    async def _write_stream(file_path: Path, *, file: UploadFile, head: bytes, max_size: int) -> None:
        """分塊落檔：先寫已讀進來的檔頭，再邊讀邊寫並累計大小，超過上限立刻中止。

        沿用「先寫 temp、成功才 rename」的原子落檔；任何失敗（含取消）都清掉 temp，
        不留半截檔案給 purge_orphans 收拾。
        """
        temp_path = file_path.with_name(f".{file_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            async with await anyio.open_file(temp_path, "xb") as file_handle:
                written_total = 0
                chunk = head
                while chunk:
                    written_total += len(chunk)
                    if written_total > max_size:
                        raise BusinessError(message=f"檔案大小超過限制（最大 {max_size // 1024 // 1024} MB）")
                    written = await file_handle.write(chunk)
                    if written != len(chunk):
                        raise OSError("incomplete file write")
                    chunk = await FileService._read_chunk(file, _STREAM_CHUNK_SIZE)
                await file_handle.flush()
            await anyio.Path(temp_path).replace(file_path)
        except BaseException as error:
            await FileService._cleanup_path_best_effort(temp_path, operation="upload_temp")
            if isinstance(error, OSError):
                raise FileStorageError() from error
            raise

    @staticmethod
    async def _commit_definitely_missing(file_id: int, expected_url: str) -> bool:
        """row 確定不是 expected_url 才回 True；確認查詢失敗視為未知，回 False 以保留檔案。"""
        try:
            return not await FileService._file_row_matches_url(file_id, expected_url)
        except Exception as verify_error:
            logger.bind(
                operation="commit_verify",
                file_id=file_id,
                verify_exception=type(verify_error).__name__,
            ).warning("commit 失敗後無法確認 FileResource 狀態，保留檔案待人工比對")
            return False

    @staticmethod
    async def _file_row_matches_url(file_id: int, expected_url: str) -> bool:
        """獨立連線查詢 FileResource 目前實際 url，不依賴可能已因例外而不可用的原 session。"""
        async with AsyncSessionLocal() as verify_session:
            result = await verify_session.execute(select(FileResource.url).where(FileResource.id == file_id))
            return result.scalar_one_or_none() == expected_url

    @staticmethod
    async def _cleanup_urls_best_effort(urls: list[str], *, operation: str) -> None:
        for url in urls:
            filename = url.rsplit("/", 1)[-1]
            await FileService._cleanup_path_best_effort(UPLOAD_DIR / filename, operation=operation)

    @staticmethod
    async def _cleanup_path_best_effort(file_path: Path, *, operation: str) -> None:
        try:
            with anyio.CancelScope(shield=True):
                await anyio.Path(file_path).unlink()
        except FileNotFoundError:
            return
        except Exception as cleanup_error:
            logger.bind(
                operation=operation,
                file_exception=type(cleanup_error).__name__,
            ).warning("檔案補償清理失敗")
