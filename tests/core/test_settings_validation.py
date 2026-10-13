"""Settings 啟動驗證單元測試（不讀 .env，直接以目前設定為基底覆寫欄位）。"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings


def _settings_with(**overrides: Any) -> Settings:
    base = settings.model_dump()
    base.update({"TURNSTILE_ENABLED": False, **overrides})
    if overrides.get("MODE") == "production":
        safe_defaults: dict[str, Any] = {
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
    """production 缺 Resend API key 或寄件者時必須啟動失敗，避免註冊成功卻寄不出驗證信（M-002）。"""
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
    """production 的 CORS 萬用字元、關閉 Turnstile、非 https／localhost 前端網址都必須啟動失敗（S2）。"""
    resend = {"api_key": "re_xxx", "from_email": "noreply@example.com"}
    with pytest.raises(ValidationError, match=match):
        _settings_with(MODE="production", RESEND=resend, **overrides)
