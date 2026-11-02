from datetime import datetime
from typing import Literal

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import FilePurpose

FileBoundStatusValue = Literal["all", "bound", "orphan", "library"]
FileMediaTypeValue = Literal["image", "video"]

_KEYWORD_MAX_LENGTH = 100


class FileAdminSearchParams(AutoSchema):
    """Admin 檔案列表查詢參數（跨 feature 綁定狀態篩選）。"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    bound_status: FileBoundStatusValue = Field(
        default="all",
        description="綁定狀態篩選：all=全部、bound=已引用、orphan=孤兒、library=素材庫",
    )
    keyword: str | None = Field(
        default=None,
        max_length=_KEYWORD_MAX_LENGTH,
        description="原始檔名關鍵字（不分大小寫的部分比對）",
    )
    media_type: FileMediaTypeValue | None = Field(
        default=None,
        description="媒體大類篩選：image=圖片、video=影片；未帶則不限",
    )


class FilePurposeUpdate(AutoSchema):
    """Admin 調整檔案用途的請求；用來把既有孤兒檔收編為素材庫或退回一般附件。"""

    purpose: FilePurpose = Field(..., description="要改成的用途：library=素材庫永久資產、attachment=一般附件")


class FileResourceRead(AutoSchema):
    """Admin 檔案清單聚合 DTO（含跨 feature is_bound）。"""

    id: int = Field(..., description="檔案庫 ID")
    url: str = Field(..., description="檔案網址")
    filename: str | None = Field(None, description="原始檔名")
    file_type: str | None = Field(None, description="MIME Type")
    purpose: FilePurpose = Field(..., description="用途：attachment=一般附件、library=素材庫永久資產")
    created_at: datetime = Field(..., description="上傳時間")
    is_bound: bool = Field(
        ...,
        description=(
            "是否被 note 附件表、food、exercise、約會地點圖片、圖片轉換 Job（來源／結果）或餐廳菜色引用（非孤兒）"
        ),
    )


class PurgeOrphansResponse(AutoSchema):
    """清除孤兒檔案的回傳格式"""

    deleted_count: int = Field(..., description="已從資料庫刪除的孤兒檔案數量")
    failed_files: list[str] = Field(
        default_factory=list,
        description="資料庫已刪除、但磁碟檔案刪除失敗而殘留的檔案 URL；需人工清理，重試 purge 不會再選到它們",
    )
