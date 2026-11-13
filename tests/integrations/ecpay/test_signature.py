"""綠界官方簽章向量、.NET 編碼相容性與竄改驗證。"""

import pytest

from app.integrations.ecpay.signature import compute_check_mac_value, verify_check_mac_value

pytestmark = pytest.mark.unit

_HASH_KEY = "pwFHCqoQZGmho4w6"
_HASH_IV = "EkRm7iFT261dpevs"
_OFFICIAL_PARAMS = {
    "TradeDesc": "促銷方案",
    "PaymentType": "aio",
    "MerchantTradeDate": "2023/03/12 15:30:23",
    "MerchantTradeNo": "ecpay20230312153023",
    "MerchantID": "3002607",
    "ReturnURL": "https://www.ecpay.com.tw/receive.php",
    "ItemName": "Apple iphone 15",
    "TotalAmount": "30000",
    "ChoosePayment": "ALL",
    "EncryptType": "1",
}
_OFFICIAL_MAC = "6C51C9E6888DE861FD62FB1DD17029FC742634498FD813DC43D4243B5685B840"


@pytest.mark.parametrize("key_case", ["original", "lower", "upper", "mixed"])
def test_compute_signature_given_official_vector_with_reordered_keys_will_match_expected_value(key_case: str) -> None:
    params: dict[str, str] = {}
    for index, (name, value) in enumerate(reversed(_OFFICIAL_PARAMS.items())):
        converted_name = name
        if key_case == "lower" or (key_case == "mixed" and index % 2 == 0):
            converted_name = name.lower()
        elif key_case in {"upper", "mixed"}:
            converted_name = name.upper()
        params[converted_name] = value

    assert compute_check_mac_value(params, hash_key=_HASH_KEY, hash_iv=_HASH_IV) == _OFFICIAL_MAC


def test_compute_signature_given_existing_check_mac_value_will_exclude_it() -> None:
    params = {**_OFFICIAL_PARAMS, "CheckMacValue": "ignored"}

    assert compute_check_mac_value(params, hash_key=_HASH_KEY, hash_iv=_HASH_IV) == _OFFICIAL_MAC


def test_compute_signature_given_special_characters_and_chinese_will_match_dotnet_encoding() -> None:
    actual = compute_check_mac_value({"Value": "-_.!*()~ 空白中文"}, hash_key="test-key", hash_iv="test-iv")

    assert actual == "A1BA307CEED6FA77CEA01CDEA0F213245308C54E1C9C0789CC8F345BBF5F3373"


@pytest.mark.parametrize(
    "overrides",
    [
        {"TotalAmount": "30001"},
        {"CheckMacValue": "0" * 64},
        {"CheckMacValue": ""},
        {"CheckMacValue": "非ASCII簽章"},
    ],
)
def test_verify_signature_given_changed_or_empty_fields_will_reject(overrides: dict[str, str]) -> None:
    params = {**_OFFICIAL_PARAMS, "CheckMacValue": _OFFICIAL_MAC, **overrides}

    assert not verify_check_mac_value(params, hash_key=_HASH_KEY, hash_iv=_HASH_IV)


def test_verify_signature_given_official_signature_will_accept() -> None:
    params = {**_OFFICIAL_PARAMS, "CheckMacValue": _OFFICIAL_MAC}

    assert verify_check_mac_value(params, hash_key=_HASH_KEY, hash_iv=_HASH_IV)


def test_verify_signature_given_missing_signature_will_reject() -> None:
    assert not verify_check_mac_value(_OFFICIAL_PARAMS, hash_key=_HASH_KEY, hash_iv=_HASH_IV)
