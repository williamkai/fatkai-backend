"""ECPay 物流電子地圖的表單組裝與回傳欄位驗證。"""

import pytest
from pydantic import AnyHttpUrl, ValidationError

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError, StoreMapUnsupportedError
from app.integrations.ecpay.logistics import ECPayLogisticsClient
from app.integrations.ecpay.schemas import StoreMapForm
from app.shared.constants import ConvenienceStoreBrand

pytestmark = pytest.mark.unit

_MAP_URL = "https://logistics-stage.ecpay.com.tw/Express/map"
_REPLY_URL = "https://api.example.com/api/v1/shop/store-map/callback"
_TOKEN = "a" * 20
_REPLY = {
    "MerchantID": "2000933",
    "MerchantTradeNo": "abc123",
    "LogisticsSubType": "UNIMARTC2C",
    "CVSStoreID": "001234",
    "CVSStoreName": "測試門市",
    "CVSAddress": "測試路 2 號",
    "CVSTelephone": None,
    "CVSOutSide": "0",
    "ExtraData": _TOKEN,
}


@pytest.fixture(autouse=True)
def merchant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ECPAY_LOGISTICS_MERCHANT_ID", "1234567")
    monkeypatch.setattr(settings, "ECPAY_LOGISTICS_MAP_URL", AnyHttpUrl(_MAP_URL))


def _build(store_brand: ConvenienceStoreBrand = ConvenienceStoreBrand.SEVEN_ELEVEN) -> StoreMapForm:
    return ECPayLogisticsClient().build_store_map_form(
        store_brand=store_brand, trade_no="abc123", reply_url=_REPLY_URL, extra_data=_TOKEN
    )


@pytest.mark.parametrize(
    "c2c,store_brand,sub_type",
    [
        (True, ConvenienceStoreBrand.SEVEN_ELEVEN, "UNIMARTC2C"),
        (True, ConvenienceStoreBrand.FAMILY_MART, "FAMIC2C"),
        (True, ConvenienceStoreBrand.HI_LIFE, "HILIFEC2C"),
        (False, ConvenienceStoreBrand.SEVEN_ELEVEN, "UNIMART"),
        (False, ConvenienceStoreBrand.FAMILY_MART, "FAMI"),
        (False, ConvenienceStoreBrand.HI_LIFE, "HILIFE"),
    ],
)
def test_build_store_map_form_given_supported_brand_will_return_map_url_and_exact_fields(
    monkeypatch: pytest.MonkeyPatch, c2c: bool, store_brand: ConvenienceStoreBrand, sub_type: str
) -> None:
    monkeypatch.setattr(settings, "ECPAY_LOGISTICS_C2C", c2c)

    form = _build(store_brand)

    assert form.action_url == _MAP_URL
    assert form.fields.model_dump() == {
        "MerchantID": "1234567",
        "MerchantTradeNo": "abc123",
        "LogisticsType": "CVS",
        "LogisticsSubType": sub_type,
        "IsCollection": "N",
        "ServerReplyURL": _REPLY_URL,
        "ExtraData": _TOKEN,
    }


def test_build_store_map_form_given_brand_without_sub_type_will_raise_unsupported() -> None:
    with pytest.raises(StoreMapUnsupportedError):
        _build(ConvenienceStoreBrand.OK_MART)


def test_build_store_map_form_given_production_without_merchant_id_will_raise_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ECPAY_LOGISTICS_MERCHANT_ID", None)
    monkeypatch.setattr(settings, "MODE", "production")

    with pytest.raises(ServiceUnavailableError) as caught:
        _build()

    assert caught.value.message == "門市地圖尚未設定"


def test_parse_store_map_callback_given_valid_fields_will_return_typed_reply() -> None:
    reply = ECPayLogisticsClient().parse_store_map_callback(_REPLY)

    assert (reply.MerchantID, reply.MerchantTradeNo, reply.LogisticsSubType) == ("2000933", "abc123", "UNIMARTC2C")
    assert (reply.CVSStoreID, reply.CVSStoreName, reply.CVSAddress) == ("001234", "測試門市", "測試路 2 號")
    assert reply.ExtraData == _TOKEN


@pytest.mark.parametrize(
    "field,value",
    [
        ("CVSStoreID", "1" * 10),
        ("CVSStoreName", "名" * 11),
        ("CVSAddress", "址" * 61),
        ("MerchantID", "1" * 11),
        ("MerchantTradeNo", "!invalid"),
        ("ExtraData", "a" * 21),
        ("LogisticsSubType", "OKMART"),
        ("CVSStoreID", None),
    ],
)
def test_parse_store_map_callback_given_field_outside_ecpay_format_will_raise_validation_error(
    field: str, value: str | None
) -> None:
    with pytest.raises(ValidationError):
        ECPayLogisticsClient().parse_store_map_callback({**_REPLY, field: value})
