"""Settings 啟動驗證單元測試（不讀 .env，直接以目前設定為基底覆寫欄位）。"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings

pytestmark = pytest.mark.unit

_PAYMENT_STAGE_URL = "https://payment-stage.ecpay.com.tw/Cashier/AioCheckOut/V5"
_UNSET_PAYMENT_SETTINGS: dict[str, Any] = {
    "ECPAY_PAYMENT_MERCHANT_ID": None,
    "ECPAY_PAYMENT_HASH_KEY": None,
    "ECPAY_PAYMENT_HASH_IV": None,
    "ECPAY_PAYMENT_URL": _PAYMENT_STAGE_URL,
}
_LIVE_PAYMENT_SETTINGS: dict[str, Any] = {
    "ECPAY_PAYMENT_MERCHANT_ID": "1234567",
    "ECPAY_PAYMENT_HASH_KEY": "live-hash-key",
    "ECPAY_PAYMENT_HASH_IV": "live-hash-iv",
    "ECPAY_PAYMENT_URL": "https://payment.ecpay.com.tw/Cashier/AioCheckOut/V5",
}


def _settings_with(**overrides: Any) -> Settings:
    base = settings.model_dump()
    base.update({"TURNSTILE_ENABLED": False, **_UNSET_PAYMENT_SETTINGS, **overrides})
    if overrides.get("MODE") == "production":
        safe_defaults: dict[str, Any] = {
            "SHOP_ENABLED": False,
            "FRONTEND_URL": "https://app.example.com",
            "BACKEND_CORS_ORIGINS": ["https://app.example.com"],
            "TURNSTILE_ENABLED": True,
            "TURNSTILE_SECRET_KEY": "secret",
        }
        base.update({key: value for key, value in safe_defaults.items() if key not in overrides})
    return Settings.model_validate(base)


@pytest.mark.unit
@pytest.mark.parametrize(
    "resend",
    [
        {"api_key": None, "from_email": "noreply@example.com"},
        {"api_key": "   ", "from_email": "noreply@example.com"},
        {"api_key": "re_xxx", "from_email": None},
    ],
)
def test_settings_given_production_without_resend_config_will_fail_validation(resend: dict[str, Any]) -> None:
    """production 缺 Resend API key 或寄件者時必須啟動失敗，避免註冊成功卻寄不出驗證信。"""
    with pytest.raises(ValidationError, match="RESEND__API_KEY"):
        _settings_with(MODE="production", RESEND=resend)


@pytest.mark.unit
def test_settings_given_production_with_resend_config_will_pass_validation() -> None:
    """production 完整設定 Resend 時可正常建立 Settings。"""
    result = _settings_with(MODE="production", RESEND={"api_key": "re_xxx", "from_email": "noreply@example.com"})

    assert result.RESEND.api_key == "re_xxx"


@pytest.mark.unit
def test_settings_given_development_without_resend_config_will_pass_validation() -> None:
    """development 允許不設定 Resend，由 ResendEmailSender 只記 log 略過寄信。"""
    result = _settings_with(MODE="development", RESEND={"api_key": None, "from_email": None})

    assert result.RESEND.api_key is None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"BACKEND_CORS_ORIGINS": ["https://app.example.com", "*"]}, "BACKEND_CORS_ORIGINS"),
        ({"TURNSTILE_ENABLED": False}, "Turnstile"),
        ({"FRONTEND_URL": "http://localhost:3000"}, "FRONTEND_URL"),
        ({"FRONTEND_URL": "http://app.example.com"}, "FRONTEND_URL"),
    ],
)
def test_settings_given_production_with_unsafe_security_config_will_fail_validation(
    overrides: dict[str, Any], match: str
) -> None:
    """production 的 CORS 萬用字元、關閉 Turnstile、非 https／localhost 前端網址都必須啟動失敗。"""
    resend = {"api_key": "re_xxx", "from_email": "noreply@example.com"}
    with pytest.raises(ValidationError, match=match):
        _settings_with(MODE="production", RESEND=resend, **overrides)


@pytest.mark.unit
@pytest.mark.parametrize("c2c,merchant", [(True, "2000933"), (False, "2000132")])
def test_shop_map_settings_given_nonproduction_without_merchant_will_select_matching_stage_default(
    c2c: bool, merchant: str
) -> None:
    result = _settings_with(MODE="development", ECPAY_LOGISTICS_MERCHANT_ID=None, ECPAY_LOGISTICS_C2C=c2c)
    assert merchant == result.ecpay_logistics_merchant_id


@pytest.mark.unit
@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"ECPAY_LOGISTICS_MERCHANT_ID": None}, "ECPAY_LOGISTICS_MERCHANT_ID"),
        ({"ECPAY_LOGISTICS_MERCHANT_ID": "2000933"}, "ECPAY_LOGISTICS_MERCHANT_ID"),
        ({"ECPAY_LOGISTICS_MERCHANT_ID": "2000132"}, "ECPAY_LOGISTICS_MERCHANT_ID"),
        ({"ECPAY_LOGISTICS_MAP_URL": "https://logistics-stage.ecpay.com.tw/Express/map"}, "ECPAY_LOGISTICS_MAP_URL"),
        ({"SERVER": {"base_url": "http://localhost:8000"}}, "SERVER__BASE_URL"),
    ],
)
def test_shop_map_settings_given_enabled_production_with_test_or_local_values_will_reject(
    overrides: dict[str, Any], match: str
) -> None:
    values: dict[str, Any] = {
        "MODE": "production",
        "SHOP_ENABLED": True,
        "RESEND": {"api_key": "re_xxx", "from_email": "noreply@example.com"},
        "ECPAY_LOGISTICS_MERCHANT_ID": "1234567",
        "ECPAY_LOGISTICS_MAP_URL": "https://logistics.ecpay.com.tw/Express/map",
        "SERVER": {"base_url": "https://api.example.com"},
        **_LIVE_PAYMENT_SETTINGS,
        **overrides,
    }
    with pytest.raises(ValidationError, match=match):
        _settings_with(**values)


@pytest.mark.unit
def test_shop_map_settings_given_enabled_production_with_explicit_live_values_will_pass() -> None:
    result = _settings_with(
        MODE="production",
        SHOP_ENABLED=True,
        RESEND={"api_key": "re_xxx", "from_email": "noreply@example.com"},
        ECPAY_LOGISTICS_MERCHANT_ID="1234567",
        ECPAY_LOGISTICS_MAP_URL="https://logistics.ecpay.com.tw/Express/map",
        SERVER={"base_url": "https://api.example.com"},
        **_LIVE_PAYMENT_SETTINGS,
    )
    assert result.ECPAY_LOGISTICS_MERCHANT_ID == "1234567"


@pytest.mark.parametrize("mode", ["development", "testing"])
def test_payment_settings_given_nonproduction_without_credentials_will_use_stage_values(mode: str) -> None:
    result = _settings_with(MODE=mode)

    assert result.ecpay_payment_merchant_id == "3002607"
    assert result.ecpay_payment_hash_key == "pwFHCqoQZGmho4w6"
    assert result.ecpay_payment_hash_iv == "EkRm7iFT261dpevs"
    assert str(result.ECPAY_PAYMENT_URL) == _PAYMENT_STAGE_URL
    assert result.ECPAY_PAYMENT_MERCHANT_ID is None
    assert result.ECPAY_PAYMENT_HASH_KEY is None
    assert result.ECPAY_PAYMENT_HASH_IV is None


@pytest.mark.parametrize(
    "configured",
    [
        ["ECPAY_PAYMENT_MERCHANT_ID"],
        ["ECPAY_PAYMENT_HASH_KEY"],
        ["ECPAY_PAYMENT_HASH_IV"],
        ["ECPAY_PAYMENT_MERCHANT_ID", "ECPAY_PAYMENT_HASH_KEY"],
        ["ECPAY_PAYMENT_MERCHANT_ID", "ECPAY_PAYMENT_HASH_IV"],
        ["ECPAY_PAYMENT_HASH_KEY", "ECPAY_PAYMENT_HASH_IV"],
    ],
)
@pytest.mark.parametrize("mode", ["development", "testing"])
def test_payment_settings_given_partial_nonproduction_credentials_will_reject(configured: list[str], mode: str) -> None:
    values = {name: _LIVE_PAYMENT_SETTINGS[name] for name in configured}
    missing = next(name for name in _UNSET_PAYMENT_SETTINGS if name not in configured)

    with pytest.raises(ValidationError, match=missing):
        _settings_with(MODE=mode, **values)


def test_payment_settings_given_explicit_nonproduction_credentials_will_preserve_values() -> None:
    result = _settings_with(MODE="development", **_LIVE_PAYMENT_SETTINGS)

    assert result.ecpay_payment_merchant_id == "1234567"
    assert result.ecpay_payment_hash_key == "live-hash-key"
    assert result.ecpay_payment_hash_iv == "live-hash-iv"
    assert str(result.ECPAY_PAYMENT_HASH_KEY) == "**********"
    assert str(result.ECPAY_PAYMENT_HASH_IV) == "**********"


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"ECPAY_PAYMENT_MERCHANT_ID": None}, "ECPAY_PAYMENT_MERCHANT_ID"),
        ({"ECPAY_PAYMENT_HASH_KEY": None}, "ECPAY_PAYMENT_HASH_KEY"),
        ({"ECPAY_PAYMENT_HASH_IV": None}, "ECPAY_PAYMENT_HASH_IV"),
        ({"ECPAY_PAYMENT_MERCHANT_ID": "3002607"}, "ECPAY_PAYMENT_MERCHANT_ID"),
        ({"ECPAY_PAYMENT_HASH_KEY": "pwFHCqoQZGmho4w6"}, "ECPAY_PAYMENT_HASH_KEY"),
        ({"ECPAY_PAYMENT_HASH_IV": "EkRm7iFT261dpevs"}, "ECPAY_PAYMENT_HASH_IV"),
        ({"ECPAY_PAYMENT_HASH_KEY": "   "}, "ECPAY_PAYMENT_HASH_KEY"),
        ({"ECPAY_PAYMENT_HASH_IV": ""}, "ECPAY_PAYMENT_HASH_IV"),
        ({"ECPAY_PAYMENT_URL": _PAYMENT_STAGE_URL}, "ECPAY_PAYMENT_URL"),
        ({"ECPAY_PAYMENT_URL": "https://other.example.com"}, "ECPAY_PAYMENT_URL"),
    ],
)
def test_payment_settings_given_enabled_production_with_invalid_values_will_reject(
    overrides: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValidationError, match=match):
        _production_shop_settings(**overrides)


def test_payment_settings_given_enabled_production_with_live_values_will_pass() -> None:
    result = _production_shop_settings()

    assert result.ecpay_payment_merchant_id == "1234567"
    assert result.ecpay_payment_hash_key == "live-hash-key"
    assert result.ecpay_payment_hash_iv == "live-hash-iv"
    assert str(result.ECPAY_PAYMENT_URL) == _LIVE_PAYMENT_SETTINGS["ECPAY_PAYMENT_URL"]


def test_payment_settings_given_disabled_production_without_values_will_pass_without_stage_fallback() -> None:
    result = _settings_with(
        MODE="production", SHOP_ENABLED=False, RESEND={"api_key": "re_xxx", "from_email": "noreply@example.com"}
    )

    assert result.ecpay_payment_merchant_id is None
    assert result.ecpay_payment_hash_key is None
    assert result.ecpay_payment_hash_iv is None


@pytest.mark.parametrize("merchant_id", ["abc123", "12345678901", ""])
def test_payment_settings_given_invalid_merchant_format_will_reject(merchant_id: str) -> None:
    with pytest.raises(ValidationError, match="ECPAY_PAYMENT_MERCHANT_ID"):
        _settings_with(MODE="development", **{**_LIVE_PAYMENT_SETTINGS, "ECPAY_PAYMENT_MERCHANT_ID": merchant_id})


def _production_shop_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "MODE": "production",
        "SHOP_ENABLED": True,
        "RESEND": {"api_key": "re_xxx", "from_email": "noreply@example.com"},
        "ECPAY_LOGISTICS_MERCHANT_ID": "1234567",
        "ECPAY_LOGISTICS_MAP_URL": "https://logistics.ecpay.com.tw/Express/map",
        "SERVER": {"base_url": "https://api.example.com"},
        **_LIVE_PAYMENT_SETTINGS,
        **overrides,
    }
    return _settings_with(**values)
