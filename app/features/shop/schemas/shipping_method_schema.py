from pydantic import ConfigDict, Field, model_validator

from app.features.shop.constants import SHIPPING_MONEY_MAX
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import ConvenienceStoreBrand, ShippingKind
from app.shared.schema_validators import reject_explicit_null_fields


class ShippingMethodCreate(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    kind: ShippingKind
    store_brand: ConvenienceStoreBrand | None = None
    fee: int = Field(ge=0, le=SHIPPING_MONEY_MAX, strict=True)
    free_shipping_threshold: int | None = Field(default=None, ge=0, le=SHIPPING_MONEY_MAX, strict=True)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=9999)

    @model_validator(mode="after")
    def validate_kind_brand(self) -> ShippingMethodCreate:
        if (self.kind == ShippingKind.STORE_PICKUP) != (self.store_brand is not None):
            raise ValueError("宅配不可指定超商品牌；超商取貨必須指定品牌")
        return self


class ShippingMethodUpdate(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100, json_schema_extra=omit_null_in_json_schema)
    kind: ShippingKind | None = Field(default=None, json_schema_extra=omit_null_in_json_schema)
    store_brand: ConvenienceStoreBrand | None = None
    fee: int | None = Field(
        default=None, ge=0, le=SHIPPING_MONEY_MAX, strict=True, json_schema_extra=omit_null_in_json_schema
    )
    free_shipping_threshold: int | None = Field(default=None, ge=0, le=SHIPPING_MONEY_MAX, strict=True)
    is_active: bool | None = Field(default=None, json_schema_extra=omit_null_in_json_schema)
    sort_order: int | None = Field(default=None, ge=0, le=9999, json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> ShippingMethodUpdate:
        reject_explicit_null_fields(self, ("name", "kind", "fee", "is_active", "sort_order"))
        return self


class ShippingMethodPublicRead(AutoSchema):
    id: int
    name: str
    kind: ShippingKind
    store_brand: ConvenienceStoreBrand | None
    fee: int
    free_shipping_threshold: int | None


class ShippingMethodRead(AutoSchema):
    id: int
    name: str
    kind: ShippingKind
    store_brand: ConvenienceStoreBrand | None
    fee: int
    free_shipping_threshold: int | None
    is_active: bool
    sort_order: int
