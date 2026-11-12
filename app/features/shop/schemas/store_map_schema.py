from typing import Literal

from pydantic import Field

from app.features.shop.constants import STORE_MAP_RAW_FIELD_MAX_LENGTH
from app.shared.base_schema import AutoSchema
from app.shared.constants import ConvenienceStoreBrand

type LogisticsSubType = Literal["UNIMARTC2C", "FAMIC2C", "HILIFEC2C", "UNIMART", "FAMI", "HILIFE"]


class StoreMapCreate(AutoSchema):
    store_brand: ConvenienceStoreBrand


class StoreMapFormFields(AutoSchema):
    MerchantID: str = Field(min_length=1, max_length=10)
    MerchantTradeNo: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    LogisticsType: Literal["CVS"] = "CVS"
    LogisticsSubType: LogisticsSubType
    IsCollection: Literal["N"] = "N"
    ServerReplyURL: str = Field(min_length=1, max_length=200)
    ExtraData: str = Field(min_length=20, max_length=20, pattern=r"^[A-Za-z0-9_-]{20}$")


class StoreMapSessionRead(AutoSchema):
    token: str = Field(min_length=20, max_length=20)
    action_url: str = Field(min_length=1, max_length=200)
    fields: StoreMapFormFields


class StoreMapCallbackForm(AutoSchema):
    """ECPay 跨站表單的原始欄位，只限制長度。

    收到的人是正在看瀏覽器的 User，欄位不合格時要導回前端而不是顯示 JSON 錯誤，
    因此嚴格驗證交給 Service 以 StoreMapCallback 進行。
    """

    MerchantID: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    MerchantTradeNo: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    LogisticsSubType: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    CVSStoreID: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    CVSStoreName: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    CVSAddress: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    CVSTelephone: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    CVSOutSide: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)
    ExtraData: str | None = Field(default=None, max_length=STORE_MAP_RAW_FIELD_MAX_LENGTH)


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


class SelectedStoreRead(AutoSchema):
    store_brand: ConvenienceStoreBrand
    store_id: str = Field(min_length=1, max_length=9)
    store_name: str = Field(min_length=1, max_length=10)
    store_address: str = Field(min_length=1, max_length=60)


class StoreMapState(AutoSchema):
    user_id: int
    store_brand: ConvenienceStoreBrand
    merchant_id: str = Field(min_length=1, max_length=10)
    trade_no: str = Field(min_length=1, max_length=20)
    sub_type: LogisticsSubType
    selected_store: SelectedStoreRead | None = None
