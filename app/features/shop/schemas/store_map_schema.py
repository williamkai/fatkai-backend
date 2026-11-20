from pydantic import Field

from app.features.shop.constants import STORE_MAP_RAW_FIELD_MAX_LENGTH
from app.integrations.ecpay.schemas import LogisticsSubType, StoreMapFormFields
from app.shared.base_schema import AutoSchema
from app.shared.constants import ConvenienceStoreBrand


class StoreMapCreate(AutoSchema):
    store_brand: ConvenienceStoreBrand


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
