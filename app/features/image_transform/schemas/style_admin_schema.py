from datetime import datetime
from typing import Self

from fastapi import File, Form, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import Field, ValidationError, model_validator

from app.features.image_transform.schemas.generation_params_schema import GenerationParams
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema

_STYLE_CODE_PATTERN = r"^[a-z][a-z0-9_]{1,29}$"
# PATCH 不可清除的欄位；明確傳入 null 視為錯誤
_NON_NULLABLE_UPDATE_FIELDS = ("name", "description", "is_active", "sort_order", "params")


class ImageTransformStyleCreate(AutoSchema):
    code: str = Field(..., pattern=_STYLE_CODE_PATTERN, description="風格代碼；小寫英數與底線，建立後不可修改")
    name: str = Field(..., min_length=1, max_length=50, description="顯示名稱")
    description: str = Field(default="", max_length=200, description="風格說明")
    is_active: bool = Field(default=True, description="是否開放一般使用者選用")
    sort_order: int = Field(default=0, ge=0, le=9999, description="排序（小到大）")
    params: GenerationParams = Field(..., description="生成參數")


class ImageTransformStyleUpdate(AutoSchema):
    name: str | None = Field(
        default=None, min_length=1, max_length=50, description="顯示名稱", json_schema_extra=omit_null_in_json_schema
    )
    description: str | None = Field(
        default=None, max_length=200, description="風格說明", json_schema_extra=omit_null_in_json_schema
    )
    is_active: bool | None = Field(
        default=None, description="是否開放一般使用者選用", json_schema_extra=omit_null_in_json_schema
    )
    sort_order: int | None = Field(
        default=None, ge=0, le=9999, description="排序（小到大）", json_schema_extra=omit_null_in_json_schema
    )
    params: GenerationParams | None = Field(
        default=None, description="生成參數（整包取代）", json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_null_fields(self) -> Self:
        for field_name in _NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} 不可設為 null")
        return self


class ImageTransformStyleAdminRead(AutoSchema):
    id: int = Field(..., description="風格 ID")
    code: str = Field(..., description="風格代碼")
    name: str = Field(..., description="顯示名稱")
    description: str = Field(..., description="風格說明")
    is_active: bool = Field(..., description="是否開放一般使用者選用")
    sort_order: int = Field(..., description="排序（小到大）")
    params: GenerationParams = Field(..., description="生成參數")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="更新時間")


class ImageTransformTrialInput:
    """[依賴注入] 管理員試跑的 multipart Form Data；params 為 GenerationParams 的 JSON 字串。"""

    def __init__(
        self,
        file: UploadFile = File(..., description="要轉換的原圖（JPG／PNG／GIF／WebP／AVIF）"),
        params: str = Form(..., max_length=20_000, description="GenerationParams 的 JSON 字串；seed 為 null 時隨機"),
    ) -> None:
        self.file = file
        try:
            self.params = GenerationParams.model_validate_json(params)
        except ValidationError as error:
            # 與一般 body 驗證失敗一致回 422，錯誤位置標在 params 欄位下
            raise RequestValidationError(
                [{**detail, "loc": ("body", "params", *detail["loc"])} for detail in error.errors()]
            ) from error
