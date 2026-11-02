from datetime import datetime

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.schema_validators import reject_explicit_null_fields

# 可調範圍只在 API 檢查（issue #20 第 3 節）；DB 只確保大於 0，之後改範圍不用 migration
_CART_HOLD_MINUTES_MIN, _CART_HOLD_MINUTES_MAX = 5, 60
_PAYMENT_GRACE_MINUTES_MIN, _PAYMENT_GRACE_MINUTES_MAX = 1, 15
_MAX_ACTIVE_CARTS_MIN, _MAX_ACTIVE_CARTS_MAX = 1, 10
_MAX_CART_QUANTITY_MIN, _MAX_CART_QUANTITY_MAX = 1, 99

_CART_HOLD_DESC = "購物車保留時長 (分鐘，5～60)；第一份餐點加入起算，整台車共用"
_PAYMENT_GRACE_DESC = "付款緩衝 (分鐘，1～15)；按「去付款」後延長的保留時間"
_MAX_ACTIVE_CARTS_DESC = "每人同時有效的購物車數 (1～10)"
_MAX_CART_QUANTITY_DESC = "每人所有有效購物車的份數合計上限 (1～99)"
_SETTING_FIELDS = (
    "cart_hold_minutes",
    "payment_grace_minutes",
    "max_active_carts_per_user",
    "max_cart_quantity_per_user",
)


class RestaurantSettingsUpdate(AutoSchema):
    """[Admin 更新請求] 部分修改餐廳設定；欄位皆可省略、不可為 null，只影響之後建立的購物車。"""

    cart_hold_minutes: int | None = Field(
        default=None,
        ge=_CART_HOLD_MINUTES_MIN,
        le=_CART_HOLD_MINUTES_MAX,
        description=_CART_HOLD_DESC,
        json_schema_extra=omit_null_in_json_schema,
    )
    payment_grace_minutes: int | None = Field(
        default=None,
        ge=_PAYMENT_GRACE_MINUTES_MIN,
        le=_PAYMENT_GRACE_MINUTES_MAX,
        description=_PAYMENT_GRACE_DESC,
        json_schema_extra=omit_null_in_json_schema,
    )
    max_active_carts_per_user: int | None = Field(
        default=None,
        ge=_MAX_ACTIVE_CARTS_MIN,
        le=_MAX_ACTIVE_CARTS_MAX,
        description=_MAX_ACTIVE_CARTS_DESC,
        json_schema_extra=omit_null_in_json_schema,
    )
    max_cart_quantity_per_user: int | None = Field(
        default=None,
        ge=_MAX_CART_QUANTITY_MIN,
        le=_MAX_CART_QUANTITY_MAX,
        description=_MAX_CART_QUANTITY_DESC,
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> RestaurantSettingsUpdate:
        reject_explicit_null_fields(self, _SETTING_FIELDS)
        return self


class RestaurantSettingsRead(AutoSchema):
    """[回傳格式] 餐廳設定（後臺）"""

    cart_hold_minutes: int = Field(..., description=_CART_HOLD_DESC)
    payment_grace_minutes: int = Field(..., description=_PAYMENT_GRACE_DESC)
    max_active_carts_per_user: int = Field(..., description=_MAX_ACTIVE_CARTS_DESC)
    max_cart_quantity_per_user: int = Field(..., description=_MAX_CART_QUANTITY_DESC)
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)")
