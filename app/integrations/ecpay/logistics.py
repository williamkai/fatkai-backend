"""綠界物流電子地圖：組出選店表單、驗證選店後經瀏覽器回傳的欄位；本身不對外連線。"""

from collections.abc import Mapping

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError, StoreMapUnsupportedError
from app.integrations.ecpay.schemas import LogisticsSubType, StoreMapCallback, StoreMapForm, StoreMapFormFields
from app.shared.constants import ConvenienceStoreBrand

_SUB_TYPES: dict[ConvenienceStoreBrand, tuple[LogisticsSubType, LogisticsSubType]] = {
    ConvenienceStoreBrand.SEVEN_ELEVEN: ("UNIMARTC2C", "UNIMART"),
    ConvenienceStoreBrand.FAMILY_MART: ("FAMIC2C", "FAMI"),
    ConvenienceStoreBrand.HI_LIFE: ("HILIFEC2C", "HILIFE"),
}
"""各超商品牌的物流子類型，依序為 C2C、B2C。"""


class ECPayLogisticsClient:
    """只處理綠界的欄位格式與商店設定，不持有選店 session，也不判斷回傳屬於哪一位 User。"""

    def build_store_map_form(
        self, *, store_brand: ConvenienceStoreBrand, trade_no: str, reply_url: str, extra_data: str
    ) -> StoreMapForm:
        sub_types = _SUB_TYPES.get(store_brand)
        if sub_types is None:
            raise StoreMapUnsupportedError()
        merchant_id = settings.ecpay_logistics_merchant_id
        if not merchant_id:
            raise ServiceUnavailableError(message="門市地圖尚未設定")
        fields = StoreMapFormFields(
            MerchantID=merchant_id,
            MerchantTradeNo=trade_no,
            LogisticsSubType=sub_types[0 if settings.ECPAY_LOGISTICS_C2C else 1],
            ServerReplyURL=reply_url,
            ExtraData=extra_data,
        )
        return StoreMapForm(action_url=str(settings.ECPAY_LOGISTICS_MAP_URL), fields=fields)

    def parse_store_map_callback(self, raw: Mapping[str, str | None]) -> StoreMapCallback:
        """欄位不符合綠界規格時拋出 pydantic `ValidationError`，由呼叫端決定如何回應瀏覽器。"""
        return StoreMapCallback.model_validate(dict(raw))
