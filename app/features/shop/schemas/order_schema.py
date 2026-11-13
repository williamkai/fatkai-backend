from datetime import datetime

from pydantic import Field

from app.features.shop.schemas.payment_schema import OrderPaymentRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import ConvenienceStoreBrand, OrderFulfilmentStatus, OrderStatus, PaymentStatus, ShippingKind


class OrderSearchParams(AutoSchema):
    status: OrderStatus | None = None
    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=20, ge=1, le=100)


class OrderAdminSearchParams(AutoSchema):
    status: OrderStatus | None = None
    fulfilment_status: OrderFulfilmentStatus | None = None
    order_number: str | None = Field(default=None, min_length=1, max_length=32, pattern=r"^[A-Z0-9]+$")
    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=20, ge=1, le=100)


class OrderShipCreate(AutoSchema):
    tracking_number: str = Field(min_length=1, max_length=100)


class OrderListRead(AutoSchema):
    order_number: str
    status: OrderStatus
    fulfilment_status: OrderFulfilmentStatus
    total: int
    created_at: datetime
    payment_deadline: datetime
    item_count: int
    summary: str


class OrderAdminListRead(AutoSchema):
    user_id: int
    order_number: str
    status: OrderStatus
    fulfilment_status: OrderFulfilmentStatus
    total: int
    created_at: datetime
    payment_deadline: datetime
    item_count: int
    summary: str


class OrderLineRead(AutoSchema):
    id: int
    variant_id: int
    product_name: str
    variant_name: str
    unit_price: int
    quantity: int
    line_total: int


class OrderDetailRead(AutoSchema):
    order_number: str
    status: OrderStatus
    fulfilment_status: OrderFulfilmentStatus
    subtotal: int
    shipping_fee: int
    total: int
    created_at: datetime
    payment_deadline: datetime
    can_start_payment: bool
    latest_payment_status: PaymentStatus | None
    buyer_note: str | None
    shipping_method_name: str
    shipping_kind: ShippingKind
    recipient_name: str
    recipient_phone: str
    postal_code: str | None
    city: str | None
    district: str | None
    address_line: str | None
    store_brand: ConvenienceStoreBrand | None
    store_id: str | None
    store_name: str | None
    store_address: str | None
    tracking_number: str | None
    shipped_at: datetime | None
    lines: list[OrderLineRead]


class OrderAdminDetailRead(AutoSchema):
    user_id: int
    order_number: str
    status: OrderStatus
    fulfilment_status: OrderFulfilmentStatus
    subtotal: int
    shipping_fee: int
    total: int
    created_at: datetime
    payment_deadline: datetime
    can_start_payment: bool
    latest_payment_status: PaymentStatus | None
    buyer_note: str | None
    shipping_method_name: str
    shipping_kind: ShippingKind
    recipient_name: str
    recipient_phone: str
    postal_code: str | None
    city: str | None
    district: str | None
    address_line: str | None
    store_brand: ConvenienceStoreBrand | None
    store_id: str | None
    store_name: str | None
    store_address: str | None
    tracking_number: str | None
    shipped_at: datetime | None
    lines: list[OrderLineRead]
    payments: list[OrderPaymentRead]
