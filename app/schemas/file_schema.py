# app/schemas/file_schema.py
from fastapi import File, Form, UploadFile
from pydantic import Field

from app.schemas.base import AutoSchema


# ==========================================
#  [Request] 檔案上傳請求 (Form Data)
# ==========================================
class FileUploadInput:
    """
    [依賴注入] 檔案上傳的 Form Data 結構
    FastAPI 中 multipart/form-data 建議透過 Depends 類別來封裝，保持 Router 乾淨
    """

    def __init__(
        self,
        file: UploadFile = File(..., description="要上傳的圖片檔案"),
        resource_type: str = Form("note", description="檔案關聯的模組 (例如: note, exercise, food)"),
    ):
        self.file = file
        self.resource_type = resource_type


# ==========================================
#  [Response] 檔案上傳回傳
# ==========================================
class FileUploadResponse(AutoSchema):
    """檔案上傳成功後的回傳格式"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="對外公開的圖片網址 (前端用這個顯示)")
    filename: str = Field(..., description="原始檔名")
