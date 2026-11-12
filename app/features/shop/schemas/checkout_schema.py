from pydantic import ConfigDict, Field, model_validator

from app.features.shop.constants import CHECKOUT_MAX_QUANTITY, CHECKOUT_MAX_VARIANTS, ORDER_AMOUNT_MAX
from app.shared.base_schema import AutoSchema


class CheckoutItem(AutoSchema):
    model_config = ConfigDict(extra="forbid")
    variant_id: int = Field(ge=1, le=ORDER_AMOUNT_MAX, strict=True)
    quantity: int = Field(ge=1, le=CHECKOUT_MAX_QUANTITY, strict=True)


def _validate_distinct_items(items: list[CheckoutItem]) -> None:
    if len({item.variant_id for item in items}) != len(items):
        raise ValueError("Product Variant ID 不可重複")


class CheckoutPreviewCreate(AutoSchema):
    model_config = ConfigDict(extra="forbid")
    items: list[CheckoutItem] = Field(min_length=1, max_length=CHECKOUT_MAX_VARIANTS)
    shipping_method_id: int | None = Field(default=None, ge=1, le=ORDER_AMOUNT_MAX)

    @model_validator(mode="after")
    def validate_items(self) -> CheckoutPreviewCreate:
        _validate_distinct_items(self.items)
        return self


class CheckoutCreate(AutoSchema):
    model_config = ConfigDict(extra="forbid")
    items: list[CheckoutItem] = Field(min_length=1, max_length=CHECKOUT_MAX_VARIANTS)
    shipping_method_id: int = Field(ge=1, le=ORDER_AMOUNT_MAX)
    shipping_address_id: int = Field(ge=1, le=ORDER_AMOUNT_MAX)
    expected_total: int = Field(ge=0, le=ORDER_AMOUNT_MAX, strict=True)
    buyer_note: str | None = Field(default=None, min_length=0, max_length=1000)

    @model_validator(mode="after")
    def validate_items(self) -> CheckoutCreate:
        _validate_distinct_items(self.items)
        return self


class CheckoutLineRead(AutoSchema):
    product_id: int
    product_name: str
    variant_id: int
    variant_name: str
    unit_price: int
    quantity: int
    line_total: int
    cover_image_url: str | None


class CheckoutPreviewRead(AutoSchema):
    lines: list[CheckoutLineRead]
    subtotal: int
    shipping_fee: int | None
    total: int | None
