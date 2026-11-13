"""綠界表單與回傳的欄位格式；欄位名稱沿用綠界規格的大小寫。"""

from typing import Literal

from pydantic import Field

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
