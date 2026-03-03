# app/services/file_service.py
import os
import shutil
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.exceptions.types import BusinessError, NotFoundError
from app.models import FileResource, User
from app.repositories.file_resource_repo import FileResourceRepository

# 設定本地儲存路徑 (專案根目錄下的 uploads 資料夾)
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


class FileService:
    def __init__(self, file_repo: FileResourceRepository):
        self.file_repo = file_repo

    async def upload_file(self, user: User, file: UploadFile, resource_type: str) -> FileResource:
        """處理檔案上傳並寫入資料庫"""

        # 1. 驗證檔案類型 (只允許圖片)
        allowed_types = ["image/jpeg", "image/png", "image/gif", "image/webp"]
        if file.content_type not in allowed_types:
            raise BusinessError(message="僅支援上傳圖片格式 (JPG, PNG, GIF, WEBP)")

        # 2. 產生唯一檔名避免覆蓋 (UUID + 原始副檔名)
        ext = os.path.splitext(file.filename)[1]
        unique_filename = f"{uuid.uuid4().hex}{ext}"

        # 3. 儲存到本地硬碟
        file_path = UPLOAD_DIR / unique_filename
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 4. 產生對外 URL (對應稍後要寫的 Router)
        # 這裡的寫法讓前端可以直接拿 URL 去 <img src="URL">
        file_url = f"{settings.API_V1_STR}/files/public/{unique_filename}"

        # 5. 寫入資料庫
        # resource_id 預設給 0，代表「已上傳但尚未綁定到具體筆記」
        file_data = {
            "user_id": user.id,
            "url": file_url,
            "filename": file.filename,
            "file_type": file.content_type,
            "resource_type": resource_type,
            "resource_id": 0,
        }
        return await self.file_repo.create(file_data)

    def get_local_file_path(self, filename: str) -> Path:
        """取得本地實體檔案路徑 (供下載/讀取 API 使用)"""
        file_path = UPLOAD_DIR / filename
        print(f"DEBUG: 正在尋找檔案，絕對路徑為: {file_path.absolute()}")
        if not file_path.exists():
            raise NotFoundError(message="找不到該圖片檔案")
        return file_path
