from datetime import datetime

from fastapi import File, Form, UploadFile
from pydantic import Field

from app.features.image_transform.models import ImageTransformJob
from app.shared.base_schema import AutoSchema
from app.shared.constants import ImageTransformStatus, ImageTransformStyle


class ImageTransformCreateInput:
    """[依賴注入] 建立圖片轉換 Job 的 multipart Form Data 結構。"""

    def __init__(
        self,
        file: UploadFile = File(..., description="要轉換的原圖（JPG／PNG／GIF／WebP）"),
        style: ImageTransformStyle = Form(default=ImageTransformStyle.CARTOON, description="轉換風格"),
    ) -> None:
        self.file = file
        self.style = style


class ImageTransformListParams(AutoSchema):
    """[查詢參數封裝] 我的圖片轉換 Job 列表分頁"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")


class ImageTransformRead(AutoSchema):
    id: int = Field(..., description="Job ID")
    style: ImageTransformStyle = Field(..., description="轉換風格")
    status: ImageTransformStatus = Field(..., description="Job 狀態")
    error_message: str | None = Field(default=None, description="失敗原因；僅 failed 時有值")
    source_url: str | None = Field(default=None, description="原圖 URL；原圖檔案被刪除時為 null")
    result_url: str | None = Field(default=None, description="結果圖 URL；尚未成功或檔案被刪除時為 null")
    created_at: datetime = Field(..., description="建立時間")
    completed_at: datetime | None = Field(default=None, description="完成時間（成功或失敗）")

    @classmethod
    def from_job(cls, job: ImageTransformJob) -> ImageTransformRead:
        """由已載入 source_file／result_file 的 Job 組出回應；URL 來自關聯的 FileResource。"""
        return cls(
            id=job.id,
            style=ImageTransformStyle(job.style),
            status=ImageTransformStatus(job.status),
            error_message=job.error_message,
            source_url=job.source_file.url if job.source_file else None,
            result_url=job.result_file.url if job.result_file else None,
            created_at=job.created_at,
            completed_at=job.completed_at,
        )
