import unicodedata
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import anyio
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
from app.features.file.utils.image_sniff import sniff_image_mime
from app.shared.constants import ALLOWED_IMAGE_TYPES

UPLOAD_DIR = settings.UPLOAD_DIR
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# 從 content-type 取得副檔名，不信任 client 提供的 filename（防止 .html 等繞過）
_CONTENT_TYPE_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


@dataclass(frozen=True, slots=True)
class _StoredFile:
    url: str
    filename: str
    file_type: str


class FileService:
    def __init__(self, session: AsyncSession, file_resource_repo: FileResourceRepository) -> None:
        self.session = session
        self.file_resource_repo = file_resource_repo

    async def upload_file(self, user_id: int, file: UploadFile) -> FileUploadResponse:
        """處理檔案上傳並寫入資料庫"""
        file_obj = await self._upload_file_uncommitted(user_id=user_id, file=file)
        await self.commit_or_cleanup(file_obj.id, file_obj.url)
        return FileUploadResponse.model_validate(file_obj)

    async def commit_or_cleanup(self, file_id: int, expected_url: str) -> None:
        """commit 目前 session；任何例外（含 CancelledError）都不能被略過清理判斷。

        commit 被取消時結果不確定：用獨立連線 shielded 重新確認該 FileResource 的 url 是否等於
        expected_url。相符代表這次交易其實已落地，不可刪除有效檔；不符（含 row 不存在）才清理磁碟。
        """
        try:
            await self.session.commit()
        except BaseException:
            with anyio.CancelScope(shield=True):
                if not await self._file_row_matches_url(file_id, expected_url):
                    await self._cleanup_urls_best_effort([expected_url], operation="commit_cancelled")
            raise

    async def get_file_by_id_for_update(self, file_id: int) -> FileResource:
        """鎖定指定檔案；供跨Feature write Use Case組合圖片生命週期。"""
        record = await self.file_resource_repo.get_by_id_for_update(file_id)
        if not record:
            raise NotFoundError(message="找不到該圖片檔案")
        return record

    async def cleanup_uncommitted_files(self, urls: list[str]) -> None:
        """補償未commit檔案；清理失敗不得遮蔽原交易錯誤。"""
        await self._cleanup_urls_best_effort(urls, operation="uncommitted_file")

    async def _upload_file_uncommitted(self, user_id: int, file: UploadFile) -> FileResource:
        """驗證並寫入圖片與 FileResource，只 flush 不 commit。"""
        stored = await self._store_upload(file)
        file_data = {
            "user_id": user_id,
            "url": stored.url,
            "filename": stored.filename,
            "file_type": stored.file_type,
        }
        try:
            return await self.file_resource_repo.create(file_data)
        except BaseException:
            await self._cleanup_urls_best_effort([stored.url], operation="upload_create")
            raise

    async def _replace_file_uncommitted(self, record: FileResource, file: UploadFile) -> str:
        """保留 FileResource ID 並替換實體圖片，只 flush 不 commit；回傳舊 URL。"""
        stored = await self._store_upload(file)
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

    async def get_owned_files_by_urls_for_update(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依ID升冪鎖定指定使用者上傳且URL符合的檔案。"""
        if not urls:
            return []
        return await self.file_resource_repo.get_by_user_and_urls_for_update(user_id=user_id, urls=urls)

    async def delete_file_records(self, records: list[FileResource]) -> int:
        """刪除已確認可清的檔案記錄（DB + 磁碟）。呼叫端須已完成綁定檢查；回傳刪除筆數。"""
        if not records:
            return 0
        disk_urls = [r.url for r in records]
        count = await self.file_resource_repo.delete_by_ids([r.id for r in records])
        await self.session.commit()
        await self.delete_from_disk(disk_urls)
        return count

    async def delete_from_disk(self, urls: list[str]) -> None:
        """在 commit 後呼叫，依 URL 清單刪除實體磁碟檔案（最壞情況為孤兒檔，可由 purge_orphans 清理）。"""
        for url in urls:
            filename = url.rsplit("/", 1)[-1]
            file_path = anyio.Path(UPLOAD_DIR / filename)
            with suppress(FileNotFoundError):
                await file_path.unlink()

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

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _store_upload(self, file: UploadFile) -> _StoredFile:
        """驗證圖片並以新 UUID 寫入磁碟。"""
        original_filename = self._validate_original_filename(file.filename)
        self._ensure_upload_dir()
        try:
            content = await file.read()
        except OSError as exc:
            raise FileStorageError() from exc
        if len(content) > MAX_FILE_SIZE:
            raise BusinessError(message=f"檔案大小超過限制（最大 {MAX_FILE_SIZE // 1024 // 1024} MB）")
        detected_mime = sniff_image_mime(content)
        if detected_mime is None or detected_mime not in ALLOWED_IMAGE_TYPES:
            raise BusinessError(message="檔案內容不是有效的圖片格式")
        if file.content_type and file.content_type != detected_mime:
            raise BusinessError(message="檔案內容與宣告的圖片格式不一致")
        unique_filename = f"{uuid.uuid4().hex}{_CONTENT_TYPE_EXT[detected_mime]}"
        await self._write_bytes(UPLOAD_DIR / unique_filename, content)
        url = f"{settings.API_V1_STR}/files/public/{unique_filename}"
        return _StoredFile(url=url, filename=original_filename, file_type=detected_mime)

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
    async def _write_bytes(file_path: Path, content: bytes) -> None:
        temp_path = file_path.with_name(f".{file_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            async with await anyio.open_file(temp_path, "xb") as file_handle:
                written = await file_handle.write(content)
                if written != len(content):
                    raise OSError("incomplete file write")
                await file_handle.flush()
            await anyio.Path(temp_path).replace(file_path)
        except BaseException as error:
            await FileService._cleanup_path_best_effort(temp_path, operation="upload_temp")
            if isinstance(error, OSError):
                raise FileStorageError() from error
            raise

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
