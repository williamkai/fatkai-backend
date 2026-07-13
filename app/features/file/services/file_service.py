import uuid
from contextlib import suppress
from pathlib import Path

import anyio
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BusinessError, NotFoundError
from app.features.file.models import FileResource
from app.features.file.repositories import FileResourceRepository
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.utils.image_sniff import sniff_image_mime
from app.shared.constants import ALLOWED_IMAGE_TYPES, UNBOUND_RESOURCE_ID, ResourceType

UPLOAD_DIR = settings.UPLOAD_DIR
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# 從 content-type 取得副檔名，不信任 client 提供的 filename（防止 .html 等繞過）
_CONTENT_TYPE_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


class FileService:
    def __init__(self, session: AsyncSession, file_resource_repo: FileResourceRepository) -> None:
        self.session = session
        self.file_resource_repo = file_resource_repo

    async def upload_file(self, user_id: int, file: UploadFile, resource_type: ResourceType) -> FileUploadResponse:
        """處理檔案上傳並寫入資料庫"""
        self._ensure_upload_dir()

        if not file.filename:
            raise BusinessError(message="無效的檔案，缺少檔案名稱")

        content = await file.read()
        if len(content) > MAX_FILE_SIZE:
            raise BusinessError(message=f"檔案大小超過限制（最大 {MAX_FILE_SIZE // 1024 // 1024} MB）")

        detected_mime = sniff_image_mime(content)
        if detected_mime is None or detected_mime not in ALLOWED_IMAGE_TYPES:
            raise BusinessError(message="檔案內容不是有效的圖片格式")

        if file.content_type and file.content_type != detected_mime:
            raise BusinessError(message="檔案內容與宣告的圖片格式不一致")

        # 副檔名由 sniff 結果決定，不信任 client filename / content-type
        ext = _CONTENT_TYPE_EXT[detected_mime]
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        file_path = UPLOAD_DIR / unique_filename
        await self._write_bytes(file_path, content)

        file_url = f"{settings.API_V1_STR}/files/public/{unique_filename}"

        file_data = {
            "user_id": user_id,
            "url": file_url,
            "filename": file.filename,
            "file_type": detected_mime,
            "resource_type": resource_type,
            "resource_id": UNBOUND_RESOURCE_ID,
        }
        try:
            file_obj = await self.file_resource_repo.create(file_data)
            await self.session.commit()
        except Exception:
            await self.delete_from_disk([file_url])
            raise
        return FileUploadResponse.model_validate(file_obj)

    async def bind_resources(self, user_id: int, urls: list[str], resource_type: str, resource_id: int) -> None:
        """將上傳後暫存的圖片綁定到對應的資源。"""
        if urls:
            await self.file_resource_repo.bind_resources(
                user_id=user_id, urls=urls, resource_type=resource_type, resource_id=resource_id
            )

    async def get_owned_files_by_urls(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """取得指定使用者上傳且 URL 符合的檔案。"""
        if not urls:
            return []
        return await self.file_resource_repo.get_by_user_and_urls(user_id=user_id, urls=urls)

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

        candidate_name = normalized.split("/")[-1]
        candidate_path = UPLOAD_DIR / candidate_name

        # 進一步用 resolve 與 parent 檢查，確保最終落點仍在 upload 目錄內
        resolved_upload_dir = UPLOAD_DIR.resolve()
        resolved_candidate = candidate_path.resolve()
        if resolved_candidate != resolved_upload_dir and resolved_upload_dir not in resolved_candidate.parents:
            raise NotFoundError(message="找不到該圖片檔案")

        if not candidate_path.exists():
            raise NotFoundError(message="找不到該圖片檔案")

        return candidate_path

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _ensure_upload_dir() -> None:
        """確保上傳目錄存在（lazy 建立，避免 import 副作用）"""
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    async def _write_bytes(file_path: Path, content: bytes) -> None:
        async with await anyio.open_file(file_path, "wb") as f:
            await f.write(content)
