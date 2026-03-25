# app/services/file_service.py
import os
import uuid
from pathlib import Path

import anyio
from fastapi import UploadFile

from app.core.config import settings
from app.core.constants import ALLOWED_IMAGE_TYPES, UNBOUND_RESOURCE_ID
from app.core.exceptions.types import BusinessError, NotFoundError
from app.models import FileResource, User
from app.repositories.file_resource_repo import FileResourceRepository

UPLOAD_DIR = settings.UPLOAD_DIR


def _ensure_upload_dir() -> None:
    """確保上傳目錄存在（lazy 建立，避免 import 副作用）"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


class FileService:
    def __init__(self, file_repo: FileResourceRepository) -> None:
        self.file_repo = file_repo

    async def upload_file(self, user: User, file: UploadFile, resource_type: str) -> FileResource:
        """處理檔案上傳並寫入資料庫"""
        _ensure_upload_dir()

        if file.content_type not in ALLOWED_IMAGE_TYPES:
            allowed = ", ".join(sorted(ALLOWED_IMAGE_TYPES))
            raise BusinessError(message=f"僅支援上傳圖片格式 ({allowed})")

        if not file.filename:
            raise BusinessError(message="無效的檔案，缺少檔案名稱")

        ext = os.path.splitext(file.filename)[1]
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        file_path = UPLOAD_DIR / unique_filename

        content = await file.read()

        async def _write() -> None:
            async with await anyio.open_file(file_path, "wb") as f:
                await f.write(content)

        await _write()

        file_url = f"{settings.API_V1_STR}/files/public/{unique_filename}"

        file_data = {
            "user_id": user.id,
            "url": file_url,
            "filename": file.filename,
            "file_type": file.content_type,
            "resource_type": resource_type,
            "resource_id": UNBOUND_RESOURCE_ID,
        }
        return await self.file_repo.create(file_data)

    def get_local_file_path(self, filename: str) -> Path:
        """取得本地實體檔案路徑 (供下載/讀取 API 使用)"""
        file_path = UPLOAD_DIR / filename
        if not file_path.exists():
            raise NotFoundError(message="找不到該圖片檔案")
        return file_path
