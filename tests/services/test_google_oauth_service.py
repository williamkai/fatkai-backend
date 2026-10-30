# tests/services/test_google_oauth_service.py
"""GoogleOAuthService 單元測試（外部 HTTP / OAuth client 以 mock）。"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from authlib.integrations.httpx_client import AsyncOAuth2Client
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.exceptions import AuthenticationError, BusinessError, GoogleOAuthUnavailableError, RedisUnavailableError
from app.features.auth.services.google_oauth_service import GoogleOAuthService


def _patch_oauth_and_userinfo(
    monkeypatch: pytest.MonkeyPatch,
    svc: GoogleOAuthService,
    *,
    userinfo_payload: dict[str, Any],
) -> None:
    svc._pop_code_verifier = AsyncMock(return_value="test-code-verifier")  # type: ignore[method-assign]

    mock_oauth_client = MagicMock(spec=AsyncOAuth2Client)
    mock_oauth_client.fetch_token = AsyncMock(return_value={"access_token": "google-access-token"})
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=mock_oauth_client),
    )

    mock_resp = MagicMock(spec=httpx.Response)
    mock_resp.status_code = 200
    mock_resp.json.return_value = userinfo_payload

    mock_http = MagicMock(spec=httpx.AsyncClient)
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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_email_longer_than_user_column_will_raise_business_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Google 回傳的 Email 超過 users.email 長度（100）時，應以業務錯誤拒絕而非 DB 錯誤。"""
    svc = GoogleOAuthService(mock_redis)
    _patch_oauth_and_userinfo(
        monkeypatch,
        svc,
        userinfo_payload={
            "sub": "google-sub-long",
            "email": "a" * 95 + "@example.com",
            "name": "Long Email",
            "email_verified": True,
        },
    )

    with pytest.raises(BusinessError, match="長度超過"):
        await svc.handle_callback(code="auth-code", state="oauth-state")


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
    oauth_client = MagicMock(spec=AsyncOAuth2Client)
    oauth_client.fetch_token = AsyncMock(
        return_value={"access_token": "google-access-token"},
        side_effect=token_error,
    )
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=oauth_client),
    )
    response = MagicMock(spec=httpx.Response, status_code=response_status, text=response_text)
    http = MagicMock(spec=httpx.AsyncClient)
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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_malformed_userinfo_json_will_raise_stable_redacted_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Google userinfo 回 200 但 json() 解析失敗（malformed body）時應轉譯為 GoogleOAuthUnavailableError。"""
    svc = GoogleOAuthService(mock_redis)
    svc._pop_code_verifier = AsyncMock(return_value="test-code-verifier")  # type: ignore[method-assign]

    oauth_client = MagicMock(spec=AsyncOAuth2Client)
    oauth_client.fetch_token = AsyncMock(return_value={"access_token": "google-access-token"})
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=oauth_client),
    )

    resp = MagicMock(spec=httpx.Response, status_code=200)
    resp.json.side_effect = ValueError("not json")
    http = MagicMock(spec=httpx.AsyncClient)
    http.get = AsyncMock(return_value=resp)
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.httpx.AsyncClient",
        MagicMock(return_value=http),
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await svc.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_userinfo_missing_sub_will_raise_stable_redacted_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Google userinfo 回 200 且是合法 JSON，但缺少必要欄位 sub 時應轉譯為 GoogleOAuthUnavailableError。"""
    svc = GoogleOAuthService(mock_redis)
    _patch_oauth_and_userinfo(
        monkeypatch,
        svc,
        userinfo_payload={"email": "user@example.com", "email_verified": True},
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await svc.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_token_response_missing_access_token_will_raise_stable_redacted_error(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Google token exchange 回 200 但 body 缺 access_token 時應轉譯為 GoogleOAuthUnavailableError。"""
    svc = GoogleOAuthService(mock_redis)
    svc._pop_code_verifier = AsyncMock(return_value="test-code-verifier")  # type: ignore[method-assign]

    oauth_client = MagicMock(spec=AsyncOAuth2Client)
    oauth_client.fetch_token = AsyncMock(return_value={"token_type": "Bearer"})
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=oauth_client),
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await svc.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorization_url_given_redis_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    """產生授權 URL 時若 PKCE code_verifier 寫入 Redis 失敗，應轉譯為 RedisUnavailableError（503）。"""
    mock_redis.setex.side_effect = RedisConnectionError("redis down")
    svc = GoogleOAuthService(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await svc.get_authorization_url()

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_redis_getdel_failure_will_raise_redis_unavailable_error(
    mock_redis: AsyncMock,
) -> None:
    """callback 換發 code_verifier 時若 Redis getdel 失敗，應轉譯為 RedisUnavailableError（503）。"""
    mock_redis.getdel.side_effect = RedisConnectionError("redis down")
    svc = GoogleOAuthService(mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await svc.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_callback_given_reused_state_will_reject_without_second_token_exchange(
    mock_redis: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PKCE verifier 以 GETDEL 單次取出；同一 state 第二次回 401，且不再呼叫 Google token endpoint。"""
    mock_redis.getdel = AsyncMock(side_effect=["test-code-verifier", None])
    oauth_client = MagicMock(spec=AsyncOAuth2Client)
    oauth_client.fetch_token = AsyncMock(return_value={"access_token": "google-access-token"})
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.AsyncOAuth2Client",
        MagicMock(return_value=oauth_client),
    )
    response = MagicMock(spec=httpx.Response, status_code=200)
    response.json.return_value = {"sub": "google-sub-1", "email": "a@example.com", "email_verified": True}
    http = MagicMock(spec=httpx.AsyncClient)
    http.get = AsyncMock(return_value=response)
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(
        "app.features.auth.services.google_oauth_service.httpx.AsyncClient", MagicMock(return_value=http)
    )
    svc = GoogleOAuthService(mock_redis)

    await svc.handle_callback(code="auth-code", state="oauth-state")
    with pytest.raises(AuthenticationError, match="OAuth state 無效或已過期"):
        await svc.handle_callback(code="auth-code", state="oauth-state")

    oauth_client.fetch_token.assert_awaited_once()
