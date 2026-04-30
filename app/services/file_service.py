# app/services/file_service.py
import os
import uuid
from pathlib import Path

import anyio
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import ALLOWED_IMAGE_TYPES, UNBOUND_RESOURCE_ID, ResourceType
from app.core.exceptions.types import BusinessError, NotFoundError
from app.repositories import FileResourceRepository, UserRepository
from app.schemas.file_schema import FileUploadResponse

UPLOAD_DIR = settings.UPLOAD_DIR
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


def _ensure_upload_dir() -> None:
    """確保上傳目錄存在（lazy 建立，避免 import 副作用）"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


class FileService:
    def __init__(
        self, session: AsyncSession, file_resource_repo: FileResourceRepository, user_repo: UserRepository
    ) -> None:
        self.session = session
        self.file_resource_repo = file_resource_repo
        self.user_repo = user_repo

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

        ext = os.path.splitext(file.filename)[1]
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
