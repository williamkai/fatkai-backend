from datetime import datetime
from typing import Literal

from fastapi import File, Form, UploadFile
from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import ResourceType

FileBoundStatusValue = Literal["all", "bound", "orphan"]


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


class FileAdminSearchParams(AutoSchema):
    """Admin 檔案列表查詢參數"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    bound_status: FileBoundStatusValue = Field(
        default="all",
        description="綁定狀態篩選：all=全部、bound=已引用、orphan=孤兒",
    )


class FileResourceRead(AutoSchema):
    """使用者檔案清單的回傳格式"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="圖片網址")
    filename: str | None = Field(None, description="原始檔名")
    file_type: str | None = Field(None, description="MIME Type")
    resource_type: str = Field(
        ...,
        description="[Deprecated] 上傳時標記的模組類型 (note/food/exercise)，不代表綁定狀態",
    )
    resource_id: int = Field(
        ...,
        description="[Deprecated] 舊版多型關聯 ID，請改看 is_bound",
    )
    created_at: datetime = Field(..., description="上傳時間")
    is_bound: bool = Field(..., description="是否被 note 附件表、food 或 exercise 引用（非孤兒）")


class PurgeOrphansResponse(AutoSchema):
    """清除孤兒檔案的回傳格式"""

    deleted_count: int = Field(..., description="已刪除的孤兒檔案數量")
