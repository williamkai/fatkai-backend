# tests/services/test_turnstile_service.py
"""TurnstileService 單元測試（settings 以 monkeypatch、HTTP 以 httpx mock）。"""

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.exceptions.types import ExternalServiceError, TurnstileUnavailableError, TurnstileVerificationError
from app.features.auth.services.turnstile_service import TurnstileService


def _patch_turnstile_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """啟用 Turnstile 並提供測試用 secret（避免觸發未設定錯誤）。"""
    monkeypatch.setattr("app.features.auth.services.turnstile_service.settings.TURNSTILE_ENABLED", True)
    monkeypatch.setattr("app.features.auth.services.turnstile_service.settings.TURNSTILE_SECRET_KEY", "test-secret-key")


def _mock_async_client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    response_mock: MagicMock,
) -> MagicMock:
    """將 httpx.AsyncClient 換成回傳可 await 的 async context manager，內含 post → response_mock。"""
    client_instance = AsyncMock(spec=httpx.AsyncClient)
    client_instance.post = AsyncMock(return_value=response_mock)

    # async context manager 替身需自訂 __aenter__/__aexit__，無合適 spec 類別
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client_instance)
    cm.__aexit__ = AsyncMock(return_value=None)

    monkeypatch.setattr("app.features.auth.services.turnstile_service.httpx.AsyncClient", MagicMock(return_value=cm))
    return client_instance


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_turnstile_disabled_will_return_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：TURNSTILE_ENABLED=False 時略過驗證並直接回傳 None。"""
    monkeypatch.setattr("app.features.auth.services.turnstile_service.settings.TURNSTILE_ENABLED", False)
    svc = TurnstileService()
    result = await svc.verify(token="any", remote_ip="127.0.0.1")
    assert result is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_empty_token_will_raise_turnstile_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：啟用時 token 空白或缺漏拋 TurnstileVerificationError。"""
    _patch_turnstile_on(monkeypatch)
    svc = TurnstileService()

    for bad in ("", "   ", "\t"):
        with pytest.raises(TurnstileVerificationError, match="缺少人機驗證權杖"):
            await svc.verify(token=bad, remote_ip="127.0.0.1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_no_secret_will_raise_external_service_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：啟用但未設定 TURNSTILE_SECRET_KEY 時拋 ExternalServiceError。"""
    monkeypatch.setattr("app.features.auth.services.turnstile_service.settings.TURNSTILE_ENABLED", True)
    monkeypatch.setattr("app.features.auth.services.turnstile_service.settings.TURNSTILE_SECRET_KEY", "")
    svc = TurnstileService()

    with pytest.raises(ExternalServiceError, match="Turnstile 未正確設定"):
        await svc.verify(token="0.x", remote_ip="127.0.0.1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_siteverify_success_will_return_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：siteverify 回 success=true 時正常回傳 None。"""
    _patch_turnstile_on(monkeypatch)
    resp = MagicMock(spec=httpx.Response)
    resp.json.return_value = {"success": True}
    client = _mock_async_client(monkeypatch, response_mock=resp)

    svc = TurnstileService()
    result = await svc.verify(token="  token-ok  ", remote_ip="203.0.113.1")

    assert result is None
    client.post.assert_awaited_once()
    call_kw = client.post.await_args
    assert call_kw[0][0] == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    posted = call_kw[1]["data"]
    assert posted["secret"] == "test-secret-key"
    assert posted["response"] == "token-ok"
    assert posted["remoteip"] == "203.0.113.1"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_siteverify_failure_will_raise_turnstile_error_with_codes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """verify：success=false 時拋 TurnstileVerificationError，並附帶 error_codes。"""
    _patch_turnstile_on(monkeypatch)
    resp = MagicMock(spec=httpx.Response)
    resp.json.return_value = {"success": False, "error-codes": ["invalid-input-response"]}
    _mock_async_client(monkeypatch, response_mock=resp)

    svc = TurnstileService()
    with pytest.raises(TurnstileVerificationError, match="人機驗證失敗") as exc_info:
        await svc.verify(token="bad", remote_ip="127.0.0.1")

    assert exc_info.value.data == {"error_codes": ["invalid-input-response"]}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_siteverify_failure_without_error_codes_will_raise_without_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """verify：success=false 且無 error-codes 時 data 為 None。"""
    _patch_turnstile_on(monkeypatch)
    resp = MagicMock(spec=httpx.Response)
    resp.json.return_value = {"success": False}
    _mock_async_client(monkeypatch, response_mock=resp)

    svc = TurnstileService()
    with pytest.raises(TurnstileVerificationError) as exc_info:
        await svc.verify(token="x", remote_ip="127.0.0.1")

    assert exc_info.value.data is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_http_error_will_raise_turnstile_unavailable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：HTTP 層錯誤時包成 TurnstileUnavailableError（503，服務暫時無法使用）。"""
    _patch_turnstile_on(monkeypatch)
    resp = MagicMock(spec=httpx.Response)
    http_err = httpx.HTTPStatusError(
        "err",
        request=MagicMock(spec=httpx.Request),
        response=MagicMock(spec=httpx.Response),
    )
    resp.raise_for_status = MagicMock(side_effect=http_err)
    _mock_async_client(monkeypatch, response_mock=resp)

    svc = TurnstileService()
    with pytest.raises(TurnstileUnavailableError, match="人機驗證服務暫時無法使用") as exc_info:
        await svc.verify(token="t", remote_ip="127.0.0.1")

    assert exc_info.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_given_json_error_will_raise_turnstile_unavailable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """verify：回應非合法 JSON（json() 拋 ValueError）時包成 TurnstileUnavailableError（503）。"""
    _patch_turnstile_on(monkeypatch)
    resp = MagicMock(spec=httpx.Response)
    resp.json.side_effect = ValueError("not json")
    _mock_async_client(monkeypatch, response_mock=resp)

    svc = TurnstileService()
    with pytest.raises(TurnstileUnavailableError, match="人機驗證服務暫時無法使用") as exc_info:
        await svc.verify(token="t", remote_ip="127.0.0.1")

    assert exc_info.value.status_code == 503
