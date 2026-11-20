"""Google OAuth client 的供應商格式、傳輸與錯誤轉譯。"""

import asyncio
import base64
import hashlib
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import AsyncOAuth2Client

from app.core.config import settings
from app.core.exceptions import ExternalServiceError, GoogleOAuthUnavailableError
from app.integrations.google.oauth import GoogleOAuthClient

pytestmark = pytest.mark.unit


@pytest.fixture
def oauth_sdk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    sdk = MagicMock(spec=AsyncOAuth2Client)
    sdk.__aenter__.return_value = sdk
    sdk.fetch_token = AsyncMock(
        spec=AsyncOAuth2Client.fetch_token, return_value={"access_token": "google-access-token"}
    )
    monkeypatch.setattr("app.integrations.google.oauth.AsyncOAuth2Client", MagicMock(return_value=sdk))
    return sdk


@pytest.fixture
def userinfo_http(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    http = MagicMock(spec=httpx.AsyncClient)
    http.__aenter__.return_value = http
    http.get.return_value = httpx.Response(
        200,
        request=httpx.Request("GET", "https://www.googleapis.com/oauth2/v3/userinfo"),
        json={"sub": "google-sub-456", "email": "verified@example.com", "email_verified": True},
    )
    monkeypatch.setattr("app.integrations.google.oauth.httpx.AsyncClient", MagicMock(return_value=http))
    return http


def test_build_authorization_url_given_configured_will_preserve_pkce_and_google_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.OAUTH.google, "client_id", "google-client-id")
    verifier = "test-code-verifier"

    url, state = GoogleOAuthClient().build_authorization_url(verifier)

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "accounts.google.com"
    assert parsed.path == "/o/oauth2/v2/auth"
    assert query["client_id"] == ["google-client-id"]
    assert query["state"] == [state]
    assert state
    assert query["scope"] == ["openid email profile"]
    assert query["redirect_uri"] == [f"{str(settings.FRONTEND_URL).rstrip('/')}/auth/google/callback"]
    assert query["code_challenge_method"] == ["S256"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert query["code_challenge"] == [challenge]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["select_account"]


def test_build_authorization_url_given_not_configured_will_raise_existing_external_service_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.OAUTH.google, "client_id", "")

    with pytest.raises(ExternalServiceError) as caught:
        GoogleOAuthClient().build_authorization_url("test-code-verifier")

    assert caught.value.status_code == 500
    assert caught.value.code == "SYS_EXTERNAL_SERVICE_ERROR"
    assert caught.value.message == "Google OAuth 尚未設定"


async def test_exchange_token_given_success_will_pass_code_and_verifier_and_close_client(oauth_sdk: MagicMock) -> None:
    token = await GoogleOAuthClient().exchange_token("auth-code", "test-code-verifier")

    assert token == "google-access-token"
    oauth_sdk.fetch_token.assert_awaited_once_with(
        "https://oauth2.googleapis.com/token", code="auth-code", code_verifier="test-code-verifier"
    )
    oauth_sdk.aclose.assert_awaited_once()


async def test_fetch_userinfo_given_success_will_send_bearer_and_preserve_vendor_payload(
    userinfo_http: MagicMock,
) -> None:
    data = await GoogleOAuthClient().fetch_userinfo("google-access-token")

    assert data == {"sub": "google-sub-456", "email": "verified@example.com", "email_verified": True}
    userinfo_http.get.assert_awaited_once_with(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": "Bearer google-access-token"},
        timeout=10,
    )
    userinfo_http.__aexit__.assert_awaited_once()


@pytest.mark.parametrize("operation", ["exchange_token", "fetch_userinfo"])
@pytest.mark.parametrize("error", [RuntimeError("UPSTREAM_CANARY"), httpx.ConnectError("TRANSPORT_CANARY")])
async def test_vendor_call_given_failure_will_raise_stable_redacted_error(
    oauth_sdk: MagicMock, userinfo_http: MagicMock, operation: str, error: Exception
) -> None:
    oauth_sdk.fetch_token.side_effect = error
    userinfo_http.get.side_effect = error

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await _invoke(GoogleOAuthClient(), operation)

    assert caught.value.status_code == 503
    assert caught.value.code == "AUTH_GOOGLE_UNAVAILABLE"
    assert caught.value.message == "Google 登入服務暫時無法使用，請稍後再試"
    assert "CANARY" not in caught.value.message
    assert caught.value.__cause__ is error


async def test_fetch_userinfo_given_error_status_will_raise_stable_redacted_error(userinfo_http: MagicMock) -> None:
    userinfo_http.get.return_value = httpx.Response(
        502, request=httpx.Request("GET", "https://google.example/userinfo"), text="UPSTREAM_BODY_CANARY"
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await GoogleOAuthClient().fetch_userinfo("google-access-token")

    assert caught.value.status_code == 503
    assert caught.value.code == "AUTH_GOOGLE_UNAVAILABLE"
    assert caught.value.message == "Google 登入服務暫時無法使用，請稍後再試"
    assert "CANARY" not in caught.value.message
    assert isinstance(caught.value.__cause__, httpx.HTTPStatusError)


async def test_fetch_userinfo_given_malformed_json_will_raise_stable_redacted_error(userinfo_http: MagicMock) -> None:
    userinfo_http.get.return_value = httpx.Response(
        200, request=httpx.Request("GET", "https://google.example/userinfo"), text="not json"
    )

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await GoogleOAuthClient().fetch_userinfo("google-access-token")

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, ValueError)


async def test_exchange_token_given_missing_access_token_will_raise_stable_redacted_error(oauth_sdk: MagicMock) -> None:
    oauth_sdk.fetch_token.return_value = {"token_type": "Bearer"}

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await GoogleOAuthClient().exchange_token("auth-code", "test-code-verifier")

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, KeyError)
    oauth_sdk.aclose.assert_awaited_once()


async def test_exchange_token_given_vendor_error_will_raise_unavailable_and_close_client(oauth_sdk: MagicMock) -> None:
    error = OAuthError(error="invalid_grant", description="UPSTREAM_CANARY")
    oauth_sdk.fetch_token.side_effect = error

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await GoogleOAuthClient().exchange_token("auth-code", "test-code-verifier")

    assert caught.value.__cause__ is error
    assert "CANARY" not in caught.value.message
    oauth_sdk.aclose.assert_awaited_once()


@pytest.mark.parametrize("operation", ["exchange_token", "fetch_userinfo"])
async def test_vendor_call_given_hanging_transport_will_timeout_and_close_client(
    oauth_sdk: MagicMock, userinfo_http: MagicMock, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    async def hang(*_args: object, **_kwargs: object) -> dict[str, Any]:
        await asyncio.Event().wait()
        return {}

    oauth_sdk.fetch_token.side_effect = hang
    userinfo_http.get.side_effect = hang
    monkeypatch.setattr("app.integrations.google.oauth._TOKEN_TIMEOUT_SECONDS", 0.001)
    monkeypatch.setattr("app.integrations.google.oauth._USERINFO_TIMEOUT_SECONDS", 0.001)

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await _invoke(GoogleOAuthClient(), operation)

    assert isinstance(caught.value.__cause__, TimeoutError)
    if operation == "exchange_token":
        oauth_sdk.aclose.assert_awaited_once()
    else:
        userinfo_http.__aexit__.assert_awaited_once()


async def _invoke(client: GoogleOAuthClient, operation: str) -> str | dict[str, Any]:
    if operation == "exchange_token":
        return await client.exchange_token("auth-code", "test-code-verifier")
    return await client.fetch_userinfo("google-access-token")
