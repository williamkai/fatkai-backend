from datetime import datetime

from fastapi import File, Form, UploadFile
from pydantic import Field

from app.features.image_transform.constants import (
    MAX_SEED,
    USER_GUIDANCE_SCALE_MAX,
    USER_GUIDANCE_SCALE_MIN,
    USER_STEPS_MAX,
    USER_STEPS_MIN,
    USER_STRENGTH_MAX,
    USER_STRENGTH_MIN,
)
from app.features.image_transform.models import ImageTransformJob
from app.features.image_transform.schemas.generation_params_schema import UserParams
from app.shared.base_schema import AutoSchema
from app.shared.constants import ImageTransformStatus


class ImageTransformParamOverrides(AutoSchema):
    """使用者覆寫的參數；None 代表沿用風格預設值。範圍已在表單層驗證。"""

    strength: float | None = None
    steps: int | None = None
    guidance_scale: float | None = None
    seed: int | None = None


class ImageTransformCreateInput:
    """[依賴注入] 建立圖片轉換 Job 的 multipart Form Data 結構。"""

    def __init__(  # noqa: PLR0913 - FastAPI 以參數宣告每個表單欄位
        self,
        file: UploadFile = File(..., description="要轉換的原圖（JPG／PNG／GIF／WebP／AVIF）"),
        style_id: int = Form(..., ge=1, description="啟用中的風格 ID"),
        strength: float | None = Form(
            default=None, ge=USER_STRENGTH_MIN, le=USER_STRENGTH_MAX, description="轉換強度；省略則用風格預設"
        ),
        steps: int | None = Form(
            default=None, ge=USER_STEPS_MIN, le=USER_STEPS_MAX, description="取樣步數；省略則用風格預設"
        ),
        guidance_scale: float | None = Form(
            default=None,
            ge=USER_GUIDANCE_SCALE_MIN,
            le=USER_GUIDANCE_SCALE_MAX,
            description="提示詞貼合度；省略則用風格預設",
        ),
        seed: int | None = Form(default=None, ge=0, le=MAX_SEED, description="固定 seed；省略則用風格預設或隨機"),
    ) -> None:
        self.file = file
        self.style_id = style_id
        self.overrides = ImageTransformParamOverrides(
            strength=strength, steps=steps, guidance_scale=guidance_scale, seed=seed
        )


class ImageTransformListParams(AutoSchema):
    """[查詢參數封裝] 我的圖片轉換 Job 列表分頁"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")


class StyleRef(AutoSchema):
    id: int = Field(..., description="風格 ID")
    code: str = Field(..., description="風格代碼")
    name: str = Field(..., description="風格名稱")


class ImageTransformRead(AutoSchema):
    id: int = Field(..., description="Job ID")
    style: StyleRef | None = Field(default=None, description="轉換風格；試跑為 null")
    is_trial: bool = Field(..., description="是否為管理員試跑")
    params: UserParams | None = Field(
        default=None,
        description="使用者可調整的實際參數（轉換強度、步數、提示詞貼合度、seed）；舊資料為 null",
    )
    status: ImageTransformStatus = Field(..., description="Job 狀態")
    error_message: str | None = Field(default=None, description="失敗原因；僅 failed 時有值")
    source_url: str | None = Field(default=None, description="原圖 URL；原圖檔案被刪除時為 null")
    result_url: str | None = Field(default=None, description="結果圖 URL；尚未成功或檔案被刪除時為 null")
    created_at: datetime = Field(..., description="建立時間")
    completed_at: datetime | None = Field(default=None, description="完成時間（成功或失敗）")

    @classmethod
    def from_job(cls, job: ImageTransformJob) -> ImageTransformRead:
        """由已載入 style／source_file／result_file 的 Job 組出回應；URL 來自關聯的 FileResource。"""
        return cls(
            id=job.id,
            style=StyleRef.model_validate(job.style) if job.style else None,
            is_trial=job.is_trial,
            params=UserParams.model_validate(job.params) if job.params else None,
            status=ImageTransformStatus(job.status),
            error_message=job.error_message,
            source_url=job.source_file.url if job.source_file else None,
            result_url=job.result_file.url if job.result_file else None,
            created_at=job.created_at,
            completed_at=job.completed_at,
        )


class StyleDefaults(AutoSchema):
    strength: float = Field(..., description="預設轉換強度")
    steps: int = Field(..., description="預設取樣步數")
    guidance_scale: float = Field(..., description="預設提示詞貼合度")
    seed: int | None = Field(default=None, description="預設 seed；null 為每次隨機")


class StyleOption(AutoSchema):
    id: int = Field(..., description="風格 ID")
    code: str = Field(..., description="風格代碼")
    name: str = Field(..., description="風格名稱")
    description: str = Field(..., description="風格說明")
    defaults: StyleDefaults = Field(..., description="使用者可調整參數的預設值")


class NumberRange(AutoSchema):
    min: float = Field(..., description="最小值")
    max: float = Field(..., description="最大值")
    step: float = Field(..., description="建議調整間距")


class ImageTransformLimits(AutoSchema):
    strength: NumberRange
    steps: NumberRange
    guidance_scale: NumberRange
    seed: NumberRange


class ImageTransformOptions(AutoSchema):
    styles: list[StyleOption] = Field(..., description="啟用中的風格，依排序")
    limits: ImageTransformLimits = Field(..., description="使用者可調整參數的範圍")
