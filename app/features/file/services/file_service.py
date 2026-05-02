# app/services/file_service.py
import uuid
from contextlib import suppress
from pathlib import Path

import anyio
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.file.repositories import FileResourceRepository
from app.features.file.schemas.file_schema import FileResourceRead, FileUploadResponse
from app.shared.constants import ALLOWED_IMAGE_TYPES, UNBOUND_RESOURCE_ID, ResourceType

UPLOAD_DIR = settings.UPLOAD_DIR
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

# 從 content-type 取得副檔名，不信任 client 提供的 filename（防止 .html 等繞過）
_CONTENT_TYPE_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def _ensure_upload_dir() -> None:
    """確保上傳目錄存在（lazy 建立，避免 import 副作用）"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


class FileService:
    def __init__(self, session: AsyncSession, file_resource_repo: FileResourceRepository) -> None:
        self.session = session
        self.file_resource_repo = file_resource_repo

    async def upload_file(self, user_id: int, file: UploadFile, resource_type: ResourceType) -> FileUploadResponse:
        """處理檔案上傳並寫入資料庫"""
        _ensure_upload_dir()

        if file.content_type not in ALLOWED_IMAGE_TYPES:
            allowed = ", ".join(sorted(ALLOWED_IMAGE_TYPES))
            raise BusinessError(message=f"僅支援上傳圖片格式 ({allowed})")

        if not file.filename:
            raise BusinessError(message="無效的檔案，缺少檔案名稱")

        content = await file.read()
        if len(content) > MAX_FILE_SIZE:
            raise BusinessError(message=f"檔案大小超過限制（最大 {MAX_FILE_SIZE // 1024 // 1024} MB）")

        # 副檔名由已驗證的 content-type 決定，不信任 client filename（防止副檔名注入）
        ext = _CONTENT_TYPE_EXT[file.content_type]  # type: ignore[index]  # content_type 已通過白名單檢查
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        file_path = UPLOAD_DIR / unique_filename

        async def _write() -> None:
            async with await anyio.open_file(file_path, "wb") as f:
                await f.write(content)

        await _write()

        file_url = f"{settings.API_V1_STR}/files/public/{unique_filename}"

        file_data = {
            "user_id": user_id,
            "url": file_url,
            "filename": file.filename,
            "file_type": file.content_type,
            "resource_type": resource_type,
            "resource_id": UNBOUND_RESOURCE_ID,
        }
        file_obj = await self.file_resource_repo.create(file_data)
        await self.session.commit()
        return FileUploadResponse.model_validate(file_obj)

    async def bind_resources(self, user_id: int, urls: list[str], resource_type: str, resource_id: int) -> None:
        """將上傳後暫存的圖片綁定到對應的資源。"""
        if urls:
            await self.file_resource_repo.bind_resources(
                user_id=user_id, urls=urls, resource_type=resource_type, resource_id=resource_id
            )

    async def purge_files_by_urls(self, urls: list[str]) -> list[str]:
        """
        刪除指定 URL 的 DB 記錄，回傳待清除的實體 URL 清單。
        由呼叫方在 commit 後呼叫 delete_from_disk() 完成磁碟刪除，
        確保 commit 失敗時不會出現 DB 有記錄、磁碟已刪的 broken URL 狀況。
        """
        if not urls:
            return []
        records = await self.file_resource_repo.get_by_urls(urls)
        if not records:
            return []
        disk_urls = [r.url for r in records]  # 在 ORM 物件過期前提取
        await self.file_resource_repo.delete_by_ids([r.id for r in records])
        return disk_urls

    async def delete_from_disk(self, urls: list[str]) -> None:
        """在 commit 後呼叫，依 URL 清單刪除實體磁碟檔案（最壞情況為孤兒檔，可由 purge_orphans 清理）。"""
        for url in urls:
            filename = url.rsplit("/", 1)[-1]
            file_path = anyio.Path(UPLOAD_DIR / filename)
            with suppress(FileNotFoundError):
                await file_path.unlink()

    async def list_files(self, user_id: int | None = None) -> list[FileResourceRead]:
        """列出檔案。user_id=None 時列出所有用戶的檔案（admin 用）。"""
        records = await self.file_resource_repo.get_all(user_id=user_id)
        return [FileResourceRead.model_validate(r) for r in records]

    async def delete_file(self, file_id: int, user_id: int | None = None) -> bool:
        """刪除單一檔案（磁碟 + DB）。user_id=None 時不限所有權（admin 用）。"""
        record = await self.file_resource_repo.get_by_id_and_user(file_id, user_id=user_id)
        if not record:
            raise NotFoundError(message="找不到該檔案，或無權限刪除")
        if record.resource_id != UNBOUND_RESOURCE_ID:
            raise AccessDeniedError(message="此檔案仍被使用中，請先從內容中移除後再刪除")
        disk_url = record.url
        await self.file_resource_repo.delete_by_ids([record.id])
        await self.session.commit()
        await self.delete_from_disk([disk_url])  # commit 成功後才刪磁碟
        return True

    async def purge_orphans(self, user_id: int | None = None) -> int:
        """清除孤兒檔案。user_id=None 時清除所有用戶的孤兒（admin 用），回傳刪除數量。"""
        orphans = await self.file_resource_repo.get_orphans(user_id=user_id)
        if not orphans:
            return 0
        disk_urls = [r.url for r in orphans]
        count = await self.file_resource_repo.delete_by_ids([r.id for r in orphans])
        await self.session.commit()
        await self.delete_from_disk(disk_urls)  # commit 成功後才刪磁碟
        return count

    async def _delete_files_from_disk(self, records: list) -> None:
        """從磁碟刪除實體檔案（async I/O，不阻塞 event loop）。"""
        for record in records:
            filename = record.url.rsplit("/", 1)[-1]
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
