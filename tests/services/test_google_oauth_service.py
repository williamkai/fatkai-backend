# tests/services/test_google_oauth_service.py
"""GoogleOAuthService 單元測試（外部 HTTP / OAuth client 以 mock）。"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import AuthenticationError, GoogleOAuthUnavailableError
from app.features.auth.services.google_oauth_service import GoogleOAuthService


def _patch_oauth_and_userinfo(
    monkeypatch: pytest.MonkeyPatch,
    svc: GoogleOAuthService,
    *,
    userinfo_payload: dict[str, Any],
) -> None:
    svc._pop_code_verifier = AsyncMock(return_value="test-code-verifier")  # type: ignore[method-assign]

    mock_oauth_client = MagicMock()
    mock_oauth_client.fetch_token = AsyncMock(return_value={"access_token": "google-access-token"})
    mock_oauth_client.aclose = AsyncMock()
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=mock_oauth_client),
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = userinfo_payload

    mock_http = MagicMock()
    mock_http.get = AsyncMock(return_value=mock_resp)
    mock_http.__aenter__ = AsyncMock(return_value=mock_http)
    mock_http.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.httpx.AsyncClient",
        MagicMock(return_value=mock_http),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_unverified_email_will_raise_authentication_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Web Google callback：email_verified=false 時應拒絕。"""
    svc = GoogleOAuthService(mock_redis)
    _patch_oauth_and_userinfo(
        monkeypatch,
        svc,
        userinfo_payload={
            "sub": "google-sub-123",
            "email": "user@example.com",
            "name": "Test User",
            "email_verified": False,
        },
    )

    with pytest.raises(AuthenticationError, match="Google 帳號的 Email 尚未驗證"):
        await svc.handle_callback(code="auth-code", state="oauth-state")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_verified_email_will_return_oauth_user_info(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Web Google callback：email_verified=true 時應回傳 OAuthUserInfo。"""
    svc = GoogleOAuthService(mock_redis)
    _patch_oauth_and_userinfo(
        monkeypatch,
        svc,
        userinfo_payload={
            "sub": "google-sub-456",
            "email": "verified@example.com",
            "name": "Verified User",
            "email_verified": True,
        },
    )

    user_info = await svc.handle_callback(code="auth-code", state="oauth-state")

    assert user_info.provider == "google"
    assert user_info.provider_id == "google-sub-456"
    assert user_info.email == "verified@example.com"
    assert user_info.email_verified is True


def _patch_callback_clients(
    monkeypatch: pytest.MonkeyPatch,
    svc: GoogleOAuthService,
    *,
    token_error: Exception | None = None,
    userinfo_error: Exception | None = None,
    response_status: int = 200,
    response_text: str = "",
) -> None:
    svc._pop_code_verifier = AsyncMock(return_value="test-code-verifier")  # type: ignore[method-assign]
    oauth_client = MagicMock()
    oauth_client.fetch_token = AsyncMock(
        return_value={"access_token": "google-access-token"},
        side_effect=token_error,
    )
    oauth_client.aclose = AsyncMock()
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=oauth_client),
    )
    response = MagicMock(status_code=response_status, text=response_text)
    http = MagicMock()
    http.get = AsyncMock(return_value=response, side_effect=userinfo_error)
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.httpx.AsyncClient",
        MagicMock(return_value=http),
    )


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("token_error", "userinfo_error", "response_status"),
    [
        (RuntimeError("TOKEN_CANARY"), None, 200),
        (None, RuntimeError("USERINFO_CANARY"), 200),
        (None, None, 502),
    ],
)
async def test_handle_callback_given_google_failure_will_raise_stable_redacted_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    token_error: Exception | None,
    userinfo_error: Exception | None,
    response_status: int,
) -> None:
    svc = GoogleOAuthService(mock_redis)
    _patch_callback_clients(
        monkeypatch,
        svc,
        token_error=token_error,
        userinfo_error=userinfo_error,
        response_status=response_status,
        response_text="UPSTREAM_BODY_CANARY",
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await svc.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503
    assert caught.value.code == "AUTH_GOOGLE_UNAVAILABLE"
    assert caught.value.message == "Google 登入服務暫時無法使用，請稍後再試"
    assert "CANARY" not in caught.value.message
