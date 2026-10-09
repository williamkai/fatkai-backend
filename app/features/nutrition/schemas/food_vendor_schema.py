from pydantic import Field, computed_field, model_validator

from app.features.nutrition.schemas._validators import reject_explicit_null_fields
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import VendorChannel

_CODE_PATTERN = r"^[a-z][a-z0-9_]{1,29}$"


class FoodVendorCreate(AutoSchema):
    """[Admin 建立請求] 新增食物廠商"""

    code: str = Field(
        ..., pattern=_CODE_PATTERN, description="穩定代碼（小寫英數與底線，建立後不可改）", examples=["family_mart"]
    )
    name: str = Field(..., min_length=1, max_length=50, description="顯示名稱", examples=["全家"])
    channel: VendorChannel = Field(..., description="通路類型")
    sort_order: int = Field(default=0, ge=0, le=9999, description="顯示排序（小到大）")
    is_active: bool = Field(default=True, description="是否啟用")


class FoodVendorUpdate(AutoSchema):
    """[Admin 更新請求] 修改食物廠商（全選填；代碼不可改）"""

    name: str | None = Field(
        default=None, min_length=1, max_length=50, description="顯示名稱", json_schema_extra=omit_null_in_json_schema
    )
    channel: VendorChannel | None = Field(
        default=None, description="通路類型", json_schema_extra=omit_null_in_json_schema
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
    def reject_required_field_nulls(self) -> FoodVendorUpdate:
        reject_explicit_null_fields(self, ("name", "channel", "sort_order", "is_active"))
        return self


class FoodVendorBrief(AutoSchema):
    """[回傳格式] 食物所屬廠商的精簡資訊"""

    id: int = Field(..., description="廠商 ID")
    name: str = Field(..., description="顯示名稱")


class FoodVendorRead(AutoSchema):
    """[回傳格式] 食物廠商"""

    id: int = Field(..., description="廠商 ID")
    code: str = Field(..., description="穩定代碼")
    name: str = Field(..., description="顯示名稱")
    channel: VendorChannel = Field(..., description="通路類型")
    sort_order: int = Field(..., description="顯示排序")
    is_active: bool = Field(..., description="是否啟用")

    @computed_field
    def channel_label(self) -> str:
        return self.channel.label
