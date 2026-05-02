from datetime import datetime

from fastapi import File, Form, UploadFile
from pydantic import Field, computed_field

from app.shared.constants import UNBOUND_RESOURCE_ID, ResourceType
from app.shared.base_schema import AutoSchema


class FileUploadInput:
    """
    [依賴注入] 檔案上傳的 Form Data 結構
    FastAPI 中 multipart/form-data 建議透過 Depends 類別來封裝，保持 Router 乾淨
    """

    def __init__(
        self,
        file: UploadFile = File(..., description="要上傳的圖片檔案"),
        resource_type: ResourceType = Form(
            ResourceType.NOTE,
            description=f"檔案關聯的模組 ({', '.join(r.value for r in ResourceType)})",
        ),
    ) -> None:
        self.file = file
        self.resource_type = resource_type


class FileUploadResponse(AutoSchema):
    """檔案上傳成功後的回傳格式"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="對外公開的圖片網址 (前端用這個顯示)")
    filename: str | None = Field(..., description="原始檔名")


class FileResourceRead(AutoSchema):
    """使用者檔案清單的回傳格式"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="圖片網址")
    filename: str | None = Field(None, description="原始檔名")
    file_type: str | None = Field(None, description="MIME Type")
    resource_type: str = Field(..., description="關聯的資源類型 (note/food/exercise)")
    resource_id: int = Field(..., description="關聯的資源 ID（0 表示未綁定）")
    created_at: datetime = Field(..., description="上傳時間")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_bound(self) -> bool:
        """是否已綁定到某個資源（非孤兒）"""
        return self.resource_id != UNBOUND_RESOURCE_ID


class PurgeOrphansResponse(AutoSchema):
    """清除孤兒檔案的回傳格式"""

    deleted_count: int = Field(..., description="已刪除的孤兒檔案數量")
