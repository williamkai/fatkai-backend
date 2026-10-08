from pydantic import Field, model_validator

from app.features.nutrition.schemas._validators import reject_explicit_null_fields
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema

_CODE_PATTERN = r"^[a-z][a-z0-9_]{1,29}$"


class FoodCategoryCreate(AutoSchema):
    """[Admin 建立請求] 新增食物分類"""

    code: str = Field(
        ..., pattern=_CODE_PATTERN, description="穩定代碼（小寫英數與底線，建立後不可改）", examples=["rice_roll"]
    )
    name: str = Field(..., min_length=1, max_length=30, description="顯示名稱", examples=["飯糰壽司"])
    sort_order: int = Field(default=0, ge=0, le=9999, description="顯示排序（小到大）")
    is_active: bool = Field(default=True, description="是否啟用")


class FoodCategoryUpdate(AutoSchema):
    """[Admin 更新請求] 修改食物分類（全選填；代碼不可改）"""

    name: str | None = Field(
        default=None, min_length=1, max_length=30, description="顯示名稱", json_schema_extra=omit_null_in_json_schema
    )
    sort_order: int | None = Field(
        default=None, ge=0, le=9999, description="顯示排序（小到大）", json_schema_extra=omit_null_in_json_schema
    )
    is_active: bool | None = Field(
        default=None,
        description="是否啟用；停用後不可再被食物選用，既有食物不受影響",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> FoodCategoryUpdate:
        reject_explicit_null_fields(self, ("name", "sort_order", "is_active"))
        return self


class FoodCategoryRead(AutoSchema):
    """[回傳格式] 食物分類"""

    id: int = Field(..., description="分類 ID")
    code: str = Field(..., description="穩定代碼")
    name: str = Field(..., description="顯示名稱")
    sort_order: int = Field(..., description="顯示排序")
    is_active: bool = Field(..., description="是否啟用")
