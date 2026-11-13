from collections.abc import Mapping
from datetime import datetime

from pydantic import ConfigDict, Field, model_validator

from app.core.exceptions import PaymentNotificationInvalidError
from app.features.shop.constants import (
    PAYMENT_NOTIFY_MAX_FIELDS,
    PAYMENT_NOTIFY_NAME_MAX_LENGTH,
    PAYMENT_NOTIFY_VALUE_MAX_LENGTH,
    PAYMENT_RESULT_TRADE_NO_MAX_LENGTH,
)
from app.integrations.ecpay.schemas import PaymentFormFields
from app.shared.base_schema import AutoSchema
from app.shared.constants import PaymentStatus


class PaymentStartRead(AutoSchema):
    action_url: str = Field(min_length=1, max_length=200)
    fields: PaymentFormFields


class PaymentNotifyForm(AutoSchema):
    """所有欄位皆保留原值；未知欄位與空值也參與驗簽。"""

    model_config = ConfigDict(extra="allow", str_strip_whitespace=False)
    __pydantic_extra__: dict[str, str] = Field(init=False)

    @model_validator(mode="before")
    @classmethod
    def validate_raw_fields(cls, values: object) -> object:
        if not isinstance(values, Mapping) or len(values) > PAYMENT_NOTIFY_MAX_FIELDS:
            raise PaymentNotificationInvalidError()
        for name, value in values.items():
            if (
                not isinstance(name, str)
                or len(name) > PAYMENT_NOTIFY_NAME_MAX_LENGTH
                or not isinstance(value, str)
                or len(value) > PAYMENT_NOTIFY_VALUE_MAX_LENGTH
            ):
                raise PaymentNotificationInvalidError()
        return values


class PaymentResultForm(AutoSchema):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=False)

    MerchantTradeNo: str | None = Field(default=None, min_length=0, max_length=PAYMENT_RESULT_TRADE_NO_MAX_LENGTH)

    @model_validator(mode="before")
    @classmethod
    def discard_invalid_trade_no(cls, values: object) -> object:
        """不合格的導回欄位視為缺值，仍回 303 而不透露驗證資訊。"""
        if isinstance(values, Mapping):
            trade_no = values.get("MerchantTradeNo")
            if trade_no is not None and (
                not isinstance(trade_no, str) or len(trade_no) > PAYMENT_RESULT_TRADE_NO_MAX_LENGTH
            ):
                return {**values, "MerchantTradeNo": None}
        return values


class OrderPaymentRead(AutoSchema):
    merchant_trade_no: str = Field(min_length=1, max_length=20)
    provider_trade_no: str | None = Field(max_length=20)
    amount: int
    status: PaymentStatus
    needs_refund: bool
    paid_at: datetime | None
    created_at: datetime
