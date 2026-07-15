from typing import cast
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient, Response

from tests.support.api_client import ApiTestSetupError, async_bearer_login, async_login, auth_headers
from tests.utility.factory import ApiUserCredentials


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_login_given_malformed_success_envelope_will_raise_typed_setup_error() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": None})
    client = cast(AsyncClient, client_mock)

    with pytest.raises(ApiTestSetupError, match="access_token"):
        await async_login(client, _credentials())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_login_given_valid_success_envelope_will_return_access_token() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": {"access_token": "test-token"}})
    client = cast(AsyncClient, client_mock)

    token = await async_login(client, _credentials())

    assert token == "test-token"
    client_mock.cookies.clear.assert_called_once_with()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_async_bearer_login_given_explicit_credentials_will_send_public_login_contract() -> None:
    client_mock = AsyncMock(spec=AsyncClient)
    client_mock.post.return_value = Response(200, json={"data": {"access_token": "admin-token"}})
    client = cast(AsyncClient, client_mock)

    token = await async_bearer_login(client, username="admin", password="secret")

    assert token == "admin-token"
    client_mock.post.assert_awaited_once_with(
        "/v1/auth/login",
        json={"username": "admin", "password": "secret", "turnstile_token": "dummy"},
    )
    client_mock.cookies.clear.assert_called_once_with()


@pytest.mark.unit
def test_auth_headers_given_access_token_will_build_bearer_header() -> None:
    assert auth_headers("test-token") == {"Authorization": "Bearer test-token"}


def _credentials() -> ApiUserCredentials:
    return ApiUserCredentials(
        user_id=1,
        username="api_user",
        email="api_user@example.com",
        password="password123",
    )
