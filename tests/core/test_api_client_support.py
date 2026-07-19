from typing import cast
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient, Cookies, Response

from tests.support.api_client import ApiTestSetupError, async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserCredentials


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_login_given_missing_access_cookie_will_raise_typed_setup_error() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": {"user": {}}})
    client_mock.cookies = Cookies()
    client = cast(AsyncClient, client_mock)

    with pytest.raises(ApiTestSetupError, match="access_token Cookie"):
        await async_login(client, _credentials())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_login_given_access_cookie_will_return_access_token() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": {"user": {}}})
    client_mock.cookies = Cookies({"access_token": "test-token"})
    client = cast(AsyncClient, client_mock)

    assert await async_login(client, _credentials()) == "test-token"
    assert len(client.cookies) == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_cookie_login_given_explicit_credentials_will_send_public_login_contract() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": {"user": {}}})
    client_mock.cookies = Cookies({"access_token": "admin-token"})
    client = cast(AsyncClient, client_mock)

    assert await async_cookie_login(client, username="admin", password="secret") == "admin-token"
    client_mock.post.assert_awaited_once_with(
        "/v1/auth/login",
        json={"username": "admin", "password": "secret", "turnstile_token": "dummy"},
    )


@pytest.mark.unit
def test_auth_headers_given_access_token_will_build_cookie_header() -> None:
    assert auth_headers("test-token") == {"Cookie": "access_token=test-token"}


def _credentials() -> ApiUserCredentials:
    return ApiUserCredentials(
        user_id=1,
        username="api_user",
        email="api_user@example.com",
        password="password123",
    )
