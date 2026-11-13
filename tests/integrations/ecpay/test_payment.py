"""綠界付款表單與通知解析的單元測試，不使用外部服務。"""

from datetime import datetime

import pytest
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from app.core.config import settings
from app.core.exceptions import BusinessError, PaymentNotificationInvalidError, ServiceUnavailableError
from app.integrations.ecpay.payment import PAYMENT_NOTIFICATION_ACK, ECPayPaymentClient
from app.integrations.ecpay.schemas import PaymentForm, PaymentFormFields
from app.integrations.ecpay.signature import compute_check_mac_value, verify_check_mac_value
from app.utils.date_utils import UTC_TZ

pytestmark = pytest.mark.unit

_MERCHANT_ID = "1234567"
_HASH_KEY = "configured-key"
_HASH_IV = "configured-iv"
_PAYMENT_URL = "https://payment-stage.ecpay.com.tw/Cashier/AioCheckOut/V5"
_RETURN_URL = "https://api.example.com/payments/notify"
_RESULT_URL = "https://api.example.com/payments/result"
_TRADE_AT = datetime(2026, 11, 13, 18, 30, 5, tzinfo=UTC_TZ)
_NOTIFICATION = {
    "MerchantID": _MERCHANT_ID,
    "MerchantTradeNo": "ecpay20261113000101",
    "StoreID": "",
    "RtnCode": "1",
    "RtnMsg": "交易成功",
    "TradeNo": "2611130000000001",
    "TradeAmt": "300",
    "PaymentDate": "2026/11/14 02:35:05",
    "PaymentType": "Credit_CreditCard",
    "PaymentTypeChargeFee": "6.0",
    "TradeDate": "2026/11/14 02:30:05",
    "PlatformID": "",
    "SimulatePaid": "0",
    "CustomField1": "",
    "CustomField2": "",
    "CustomField3": "",
    "CustomField4": "",
    "NewField": "  未知欄位保留前後空白 ~  ",
}


@pytest.fixture(autouse=True)
def merchant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ECPAY_PAYMENT_MERCHANT_ID", _MERCHANT_ID)
    monkeypatch.setattr(settings, "ECPAY_PAYMENT_HASH_KEY", SecretStr(_HASH_KEY))
    monkeypatch.setattr(settings, "ECPAY_PAYMENT_HASH_IV", SecretStr(_HASH_IV))
    monkeypatch.setattr(settings, "ECPAY_PAYMENT_URL", AnyHttpUrl(_PAYMENT_URL))


def _build(
    *, trade_at: datetime = _TRADE_AT, description: str = "付款測試", item_name: str = "測試商品"
) -> PaymentForm:
    return ECPayPaymentClient().build_checkout_form(
        trade_no="ecpay20261113000101",
        trade_at=trade_at,
        amount=300,
        description=description,
        item_name=item_name,
        return_url=_RETURN_URL,
        order_result_url=_RESULT_URL,
    )


def _signed(params: dict[str, str]) -> dict[str, str]:
    return ECPayPaymentClient().sign_notification(params)


def test_sign_notification_given_raw_fields_will_preserve_values_and_replace_signature() -> None:
    fields = {**_NOTIFICATION, "CheckMacValue": "stale"}
    signed = ECPayPaymentClient().sign_notification(fields)
    assert fields["CheckMacValue"] == "stale"
    assert signed == {
        **_NOTIFICATION,
        "CheckMacValue": compute_check_mac_value(_NOTIFICATION, hash_key=_HASH_KEY, hash_iv=_HASH_IV),
    }
    assert verify_check_mac_value(signed, hash_key=_HASH_KEY, hash_iv=_HASH_IV)


@pytest.mark.parametrize("field", ["ECPAY_PAYMENT_MERCHANT_ID", "ECPAY_PAYMENT_HASH_KEY", "ECPAY_PAYMENT_HASH_IV"])
def test_sign_notification_given_missing_configuration_will_raise_unavailable(
    monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    monkeypatch.setattr(settings, "MODE", "production")
    monkeypatch.setattr(settings, field, None)
    with pytest.raises(ServiceUnavailableError):
        ECPayPaymentClient().sign_notification(_NOTIFICATION)


def test_build_form_given_valid_values_will_return_exact_fields_and_valid_signature() -> None:
    form = _build()
    fields = form.fields.model_dump()
    signature = fields.pop("CheckMacValue")

    assert form.action_url == _PAYMENT_URL
    assert fields == {
        "MerchantID": _MERCHANT_ID,
        "MerchantTradeNo": "ecpay20261113000101",
        "MerchantTradeDate": "2026/11/14 02:30:05",
        "PaymentType": "aio",
        "TotalAmount": 300,
        "TradeDesc": "付款測試",
        "ItemName": "測試商品",
        "ReturnURL": _RETURN_URL,
        "OrderResultURL": _RESULT_URL,
        "ChoosePayment": "Credit",
        "EncryptType": 1,
    }
    params = {name: str(value) for name, value in fields.items()}
    assert verify_check_mac_value({**params, "CheckMacValue": signature}, hash_key=_HASH_KEY, hash_iv=_HASH_IV)


def test_build_form_given_whitespace_in_submitted_values_will_sign_exact_strings() -> None:
    form = _build(description=" 付款測試 ", item_name=" 測試商品 ")
    params = {name: str(value) for name, value in form.fields.model_dump().items()}

    assert form.fields.TradeDesc == " 付款測試 "
    assert form.fields.ItemName == " 測試商品 "
    assert verify_check_mac_value(params, hash_key=_HASH_KEY, hash_iv=_HASH_IV)


@pytest.mark.parametrize("field", ["ECPAY_PAYMENT_MERCHANT_ID", "ECPAY_PAYMENT_HASH_KEY", "ECPAY_PAYMENT_HASH_IV"])
def test_build_form_given_missing_configuration_will_raise_unavailable(
    monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    monkeypatch.setattr(settings, "MODE", "production")
    monkeypatch.setattr(settings, field, None)

    with pytest.raises(ServiceUnavailableError, match="線上付款尚未設定"):
        _build()


@pytest.mark.parametrize(
    "overrides",
    [
        {"MerchantTradeNo": "not-alphanumeric!"},
        {"MerchantTradeNo": "a" * 21},
        {"TotalAmount": 0},
        {"TotalAmount": True},
        {"TradeDesc": ""},
        {"TradeDesc": "說" * 201},
        {"ItemName": ""},
        {"ItemName": "名" * 401},
        {"ReturnURL": "https://example.com/" + "a" * 200},
        {"OrderResultURL": _RETURN_URL},
    ],
)
def test_form_fields_given_invalid_values_will_reject(overrides: dict[str, str | int]) -> None:
    with pytest.raises(ValidationError):
        PaymentFormFields.model_validate({**_build().fields.model_dump(), **overrides})


def test_build_form_given_naive_datetime_will_raise_business_error() -> None:
    with pytest.raises(BusinessError, match="付款時間必須包含時區"):
        _build(trade_at=_TRADE_AT.replace(tzinfo=None))


@pytest.mark.parametrize("simulated", [False, True])
def test_parse_notification_given_paid_payload_will_return_translated_fields_and_original_payload(
    simulated: bool,
) -> None:
    payload = {**_NOTIFICATION, "SimulatePaid": "1" if simulated else "0"}
    notification = ECPayPaymentClient().parse_notification(_signed(payload))

    assert notification.merchant_trade_no == payload["MerchantTradeNo"]
    assert notification.provider_trade_no == payload["TradeNo"]
    assert notification.paid is True
    assert notification.rtn_code == 1
    assert notification.rtn_msg == "交易成功"
    assert notification.amount == 300
    assert notification.paid_at == datetime(2026, 11, 13, 18, 35, 5, tzinfo=UTC_TZ)
    assert notification.payment_type == "Credit_CreditCard"
    assert notification.simulated is simulated
    assert notification.payload == payload
    assert notification.model_dump()["payload"] == payload
    assert PAYMENT_NOTIFICATION_ACK == "1|OK"


def test_parse_notification_given_failed_payment_with_empty_date_will_return_not_paid() -> None:
    payload = {**_NOTIFICATION, "RtnCode": "10100001", "RtnMsg": "付款失敗", "PaymentDate": ""}

    notification = ECPayPaymentClient().parse_notification(_signed(payload))

    assert notification.paid is False
    assert notification.rtn_code == 10100001
    assert notification.paid_at is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("MerchantID", "9999999"),
        ("TradeAmt", "three hundred"),
        ("TradeAmt", "300.0"),
        ("RtnCode", "paid"),
        ("PaymentDate", "2026-11-13T18:35:05Z"),
        ("PaymentDate", "2026/02/30 01:00:00"),
        ("PaymentDate", "2026/1/1 01:00:00"),
        ("MerchantTradeNo", "!invalid"),
        ("TradeNo", ""),
        ("SimulatePaid", "invalid"),
        ("SimulatePaid", "2"),
    ],
)
def test_parse_notification_given_signed_malformed_field_will_raise_typed_error(field: str, value: str) -> None:
    with pytest.raises(PaymentNotificationInvalidError) as caught:
        ECPayPaymentClient().parse_notification(_signed({**_NOTIFICATION, field: value}))

    assert caught.value.status_code == 400
    assert caught.value.code == "SHOP_PAYMENT_NOTIFICATION_INVALID"


@pytest.mark.parametrize(
    "field",
    [
        "MerchantID",
        "MerchantTradeNo",
        "TradeNo",
        "RtnCode",
        "TradeAmt",
    ],
)
def test_parse_notification_given_missing_required_field_will_raise_typed_error(field: str) -> None:
    payload = {name: value for name, value in _NOTIFICATION.items() if name != field}

    with pytest.raises(PaymentNotificationInvalidError) as caught:
        ECPayPaymentClient().parse_notification(_signed(payload))

    assert isinstance(caught.value.__cause__, KeyError)


def test_parse_notification_given_descriptive_fields_absent_will_still_record_paid_notification() -> None:
    """說明性質的欄位缺少時不得拒絕已付款的通知。"""
    optional = {"RtnMsg", "PaymentDate", "PaymentType", "SimulatePaid"}
    payload = {name: value for name, value in _NOTIFICATION.items() if name not in optional}

    notification = ECPayPaymentClient().parse_notification(_signed(payload))

    assert (notification.paid, notification.simulated, notification.paid_at) == (True, False, None)
    assert (notification.rtn_msg, notification.payment_type) == ("", "")


@pytest.mark.parametrize("signature", [None, "", "0" * 64, "錯誤簽章"])
def test_parse_notification_given_bad_or_missing_signature_will_raise_typed_error(signature: str | None) -> None:
    payload = dict(_NOTIFICATION)
    if signature is not None:
        payload["CheckMacValue"] = signature

    with pytest.raises(PaymentNotificationInvalidError):
        ECPayPaymentClient().parse_notification(payload)


@pytest.mark.parametrize("field", ["NewField", "StoreID", "CHECKMACVALUE"])
def test_parse_notification_given_tampered_extra_field_will_reject_signature(field: str) -> None:
    payload = _signed(_NOTIFICATION)
    payload[field] = "changed"

    with pytest.raises(PaymentNotificationInvalidError):
        ECPayPaymentClient().parse_notification(payload)
