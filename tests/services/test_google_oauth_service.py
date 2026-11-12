"""GoogleOAuthService 的 PKCE 狀態、驗證與內部映射。"""

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.exceptions import AuthenticationError, BusinessError, GoogleOAuthUnavailableError, RedisUnavailableError
from app.features.auth.services.google_oauth_service import GoogleOAuthService
from app.integrations.google.oauth import GoogleOAuthClient

pytestmark = pytest.mark.unit


@pytest.fixture
def google_client() -> AsyncMock:
    client = AsyncMock(spec=GoogleOAuthClient)
    client.build_authorization_url.return_value = ("https://google.example/auth", "oauth-state")
    client.exchange_token.return_value = "google-access-token"
    client.fetch_userinfo.return_value = {
        "sub": "google-sub-456",
        "email": "verified@example.com",
        "name": "Verified User",
        "email_verified": True,
    }
    return client


@pytest.fixture
def service(mock_redis: AsyncMock, google_client: AsyncMock) -> GoogleOAuthService:
    redis_spec = Redis()
    mock_redis.getdel = AsyncMock(spec=redis_spec.getdel, return_value="test-code-verifier")
    mock_redis.setex = AsyncMock(spec=redis_spec.setex)
    return GoogleOAuthService(redis=mock_redis, client=google_client)


async def test_handle_callback_given_unverified_email_will_raise_authentication_error(
    service: GoogleOAuthService, google_client: AsyncMock
) -> None:
    google_client.fetch_userinfo.return_value["email_verified"] = False

    with pytest.raises(AuthenticationError, match="Google 帳號的 Email 尚未驗證"):
        await service.handle_callback(code="auth-code", state="oauth-state")


@pytest.mark.parametrize("verified", [True, "true"])
async def test_handle_callback_given_verified_email_will_return_oauth_user_info(
    service: GoogleOAuthService, google_client: AsyncMock, mock_redis: AsyncMock, verified: bool | str
) -> None:
    google_client.fetch_userinfo.return_value["email_verified"] = verified

    user_info = await service.handle_callback(code="auth-code", state="oauth-state")

    assert user_info.provider == "google"
    assert user_info.provider_id == "google-sub-456"
    assert user_info.email == "verified@example.com"
    assert user_info.email_verified is True
    assert user_info.name == "Verified User"
    assert user_info.picture is None
    mock_redis.getdel.assert_awaited_once_with("oauth_pkce:oauth-state")
    google_client.exchange_token.assert_awaited_once_with("auth-code", "test-code-verifier")
    google_client.fetch_userinfo.assert_awaited_once_with("google-access-token")


async def test_handle_callback_given_email_longer_than_user_column_will_raise_business_error(
    service: GoogleOAuthService, google_client: AsyncMock
) -> None:
    google_client.fetch_userinfo.return_value["email"] = "a" * 95 + "@example.com"

    with pytest.raises(BusinessError, match="長度超過"):
        await service.handle_callback(code="auth-code", state="oauth-state")


@pytest.mark.parametrize("missing", ["sub", "email"])
async def test_handle_callback_given_userinfo_missing_required_field_will_raise_stable_redacted_error(
    service: GoogleOAuthService, google_client: AsyncMock, missing: str
) -> None:
    del google_client.fetch_userinfo.return_value[missing]

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await service.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, KeyError)


async def test_get_authorization_url_given_valid_client_will_store_pkce_for_five_minutes(
    service: GoogleOAuthService, google_client: AsyncMock, mock_redis: AsyncMock
) -> None:
    url, state = await service.get_authorization_url()

    assert (url, state) == ("https://google.example/auth", "oauth-state")
    verifier = google_client.build_authorization_url.call_args.args[0]
    assert isinstance(verifier, str)
    assert len(verifier) >= 43
    mock_redis.setex.assert_awaited_once_with("oauth_pkce:oauth-state", 300, verifier)


async def test_get_authorization_url_given_redis_failure_will_raise_redis_unavailable_error(
    service: GoogleOAuthService, mock_redis: AsyncMock
) -> None:
    mock_redis.setex.side_effect = RedisConnectionError("redis down")

    with pytest.raises(RedisUnavailableError) as caught:
        await service.get_authorization_url()

    assert caught.value.status_code == 503


async def test_handle_callback_given_redis_getdel_failure_will_raise_redis_unavailable_error(
    service: GoogleOAuthService, mock_redis: AsyncMock, google_client: AsyncMock
) -> None:
    mock_redis.getdel.side_effect = RedisConnectionError("redis down")

    with pytest.raises(RedisUnavailableError) as caught:
        await service.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value.status_code == 503
    google_client.exchange_token.assert_not_called()


async def test_handle_callback_given_reused_state_will_reject_without_second_token_exchange(
    service: GoogleOAuthService, mock_redis: AsyncMock, google_client: AsyncMock
) -> None:
    mock_redis.getdel.side_effect = ["test-code-verifier", None]

    await service.handle_callback(code="auth-code", state="oauth-state")
    with pytest.raises(AuthenticationError, match="OAuth state 無效或已過期"):
        await service.handle_callback(code="auth-code", state="oauth-state")

    google_client.exchange_token.assert_awaited_once()


@pytest.mark.parametrize("operation", ["exchange_token", "fetch_userinfo"])
async def test_handle_callback_given_client_failure_will_propagate_typed_error(
    service: GoogleOAuthService, google_client: AsyncMock, operation: str
) -> None:
    error = GoogleOAuthUnavailableError()
    getattr(google_client, operation).side_effect = error

    with pytest.raises(GoogleOAuthUnavailableError) as caught:
        await service.handle_callback(code="auth-code", state="oauth-state")

    assert caught.value is error
