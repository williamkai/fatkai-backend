"""綠界表單與回傳的欄位格式；欄位名稱沿用綠界規格的大小寫。"""

from datetime import datetime
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from app.shared.base_schema import AutoSchema

type LogisticsSubType = Literal["UNIMARTC2C", "FAMIC2C", "HILIFEC2C", "UNIMART", "FAMI", "HILIFE"]


class StoreMapFormFields(AutoSchema):
    MerchantID: str = Field(min_length=1, max_length=10)
    MerchantTradeNo: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    LogisticsType: Literal["CVS"] = "CVS"
    LogisticsSubType: LogisticsSubType
    IsCollection: Literal["N"] = "N"
    ServerReplyURL: str = Field(min_length=1, max_length=200)
    ExtraData: str = Field(min_length=20, max_length=20, pattern=r"^[A-Za-z0-9_-]{20}$")


class StoreMapForm(AutoSchema):
    """瀏覽器要送往綠界電子地圖的表單：送出網址與全部欄位。"""

    action_url: str = Field(min_length=1, max_length=200)
    fields: StoreMapFormFields


class StoreMapCallback(AutoSchema):
    MerchantID: str = Field(min_length=1, max_length=10)
    MerchantTradeNo: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    LogisticsSubType: LogisticsSubType
    CVSStoreID: str = Field(min_length=1, max_length=9)
    CVSStoreName: str = Field(min_length=1, max_length=10)
    CVSAddress: str = Field(min_length=1, max_length=60)
    CVSTelephone: str | None = Field(default=None, max_length=20)
    CVSOutSide: str | None = Field(default=None, max_length=20)
    ExtraData: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")


class PaymentFormFields(AutoSchema):
    """綠界 AioCheckOut 的十二個表單欄位。"""

    model_config = ConfigDict(str_strip_whitespace=False)

    MerchantID: str = Field(min_length=1, max_length=10, pattern=r"^[0-9]+$")
    MerchantTradeNo: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    MerchantTradeDate: str = Field(min_length=19, max_length=20)
    PaymentType: Literal["aio"] = "aio"
    TotalAmount: int = Field(strict=True, gt=0)
    TradeDesc: str = Field(min_length=1, max_length=200)
    ItemName: str = Field(min_length=1, max_length=400)
    ReturnURL: str = Field(min_length=1, max_length=200)
    OrderResultURL: str = Field(min_length=1, max_length=200)
    ChoosePayment: Literal["Credit"] = "Credit"
    EncryptType: Literal[1] = 1
    CheckMacValue: str = Field(min_length=64, max_length=64, pattern=r"^[0-9A-F]{64}$")

    @model_validator(mode="after")
    def _validate_result_urls(self) -> Self:
        if self.ReturnURL == self.OrderResultURL:
            raise ValueError("ReturnURL 與 OrderResultURL 必須不同")
        return self


class PaymentForm(AutoSchema):
    """瀏覽器送往綠界付款頁的網址與已簽章欄位。"""

    action_url: str = Field(min_length=1, max_length=200)
    fields: PaymentFormFields


class PaymentNotification(AutoSchema):
    """驗證後的付款通知；payload 保留原始欄位且排除簽章。"""

    model_config = ConfigDict(str_strip_whitespace=False)

    merchant_trade_no: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    provider_trade_no: str = Field(min_length=1, max_length=20)
    paid: bool
    rtn_code: int
    rtn_msg: str
    amount: int
    paid_at: datetime | None
    payment_type: str
    simulated: bool
    payload: dict[str, str]
