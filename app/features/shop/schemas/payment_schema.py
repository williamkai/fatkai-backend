from datetime import datetime

from pydantic import Field

from app.integrations.ecpay.schemas import PaymentFormFields
from app.shared.base_schema import AutoSchema
from app.shared.constants import PaymentStatus


class PaymentStartRead(AutoSchema):
    action_url: str = Field(min_length=1, max_length=200)
    fields: PaymentFormFields


class OrderPaymentRead(AutoSchema):
    merchant_trade_no: str = Field(min_length=1, max_length=20)
    provider_trade_no: str | None = Field(max_length=20)
    amount: int
    status: PaymentStatus
    needs_refund: bool
    paid_at: datetime | None
    created_at: datetime
