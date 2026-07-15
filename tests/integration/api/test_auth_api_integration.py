from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient, Response

from app.api.dependencies import ResendEmailSender
from app.core.config import settings

_BASE = settings.API_V1_STR
_PASSWORD = "Password123"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class CapturedEmail:
    to_email: str
    verify_link: str


class CapturedEmailSender(ResendEmailSender):
    def __init__(self) -> None:
        self.captured: list[CapturedEmail] = []

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        self.captured.append(CapturedEmail(to_email=to_email, verify_link=verify_link))


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    token_type: str


@pytest_asyncio.fixture(loop_scope="session")
async def auth_client(async_client: AsyncClient) -> AsyncIterator[AsyncClient]:
    """隔離 session-scoped client 的驗證 Cookie。"""
    async_client.cookies.clear()
    try:
        yield async_client
    finally:
        async_client.cookies.clear()


@pytest_asyncio.fixture(loop_scope="session")
async def captured_email_sender(transactional_app: FastAPI) -> AsyncIterator[CapturedEmailSender]:
    """攔截驗證信，並在測試結束後還原既有 dependency override。"""
    sender = CapturedEmailSender()
    previous_override = transactional_app.dependency_overrides.get(ResendEmailSender)

    def provide_captured_email_sender() -> CapturedEmailSender:
        return sender

    transactional_app.dependency_overrides[ResendEmailSender] = provide_captured_email_sender
    try:
        yield sender
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(ResendEmailSender, None)
        else:
            transactional_app.dependency_overrides[ResendEmailSender] = previous_override


async def test_register_verify_login_refresh_given_valid_registration_will_succeed(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    register_response = await _register(
        auth_client,
        username="api_user_1",
        email="api_verify1@example.com",
    )
    verification_token = _assert_registration_contract(
        register_response,
        captured_email_sender,
        email="api_verify1@example.com",
    )

    _assert_verification_succeeds(await _verify(auth_client, verification_token))
    login_tokens = _assert_token_pair(await _login(auth_client, username="api_user_1"))
    refresh_tokens = _assert_token_pair(await _refresh(auth_client, login_tokens.refresh_token))

    assert refresh_tokens.access_token != login_tokens.access_token
    assert refresh_tokens.refresh_token != login_tokens.refresh_token


async def test_resend_verification_given_pending_registration_will_revoke_old_token(
    auth_client: AsyncClient,
    captured_email_sender: CapturedEmailSender,
) -> None:
    email = "api_verify2@example.com"
    register_response = await _register(
        auth_client,
        username="api_user_2",
        email=email,
    )
    old_token = _assert_registration_contract(register_response, captured_email_sender, email=email)

    resend_response = await _resend_verification(auth_client, email)
    new_token = _assert_resend_contract(resend_response, captured_email_sender, email=email)
    assert new_token != old_token
    _assert_verification_fails(await _verify(auth_client, old_token))
    _assert_verification_succeeds(await _verify(auth_client, new_token))
    _assert_token_pair(await _login(auth_client, username="api_user_2"))


async def _register(
    client: AsyncClient,
    *,
    username: str,
    email: str,
) -> Response:
    return await client.post(
        f"{_BASE}/users/register",
        json={
            "username": username,
            "email": email,
            "password": _PASSWORD,
            "turnstile_token": "dummy",
        },
    )


async def _resend_verification(client: AsyncClient, email: str) -> Response:
    return await client.post(
        f"{_BASE}/auth/resend-verification",
        json={"email": email, "turnstile_token": "dummy"},
    )


async def _verify(client: AsyncClient, token: str) -> Response:
    return await client.post(f"{_BASE}/auth/verify-email", json={"token": token})


def _assert_registration_contract(
    response: Response,
    sender: CapturedEmailSender,
    *,
    email: str,
) -> str:
    data = _success_data(response)
    assert "帳號已建立" in _required_str(data, "message")
    assert len(sender.captured) == 1
    captured = sender.captured[0]
    assert captured.to_email == email
    return _extract_token_from_verify_link(captured.verify_link)


def _assert_resend_contract(
    response: Response,
    sender: CapturedEmailSender,
    *,
    email: str,
) -> str:
    data = _success_data(response)
    assert "已重新寄出驗證信" in _required_str(data, "message")
    assert len(sender.captured) == 2
    captured = sender.captured[1]
    assert captured.to_email == email
    return _extract_token_from_verify_link(captured.verify_link)


def _assert_verification_succeeds(response: Response) -> None:
    data = _success_data(response)
    assert "驗證成功" in _required_str(data, "message")


def _assert_verification_fails(response: Response) -> None:
    assert response.status_code == 401
    body = _json_object(response)
    assert body.get("result") is False
    assert body.get("code") == "AUTH_FAILED"
    assert body.get("data") is None
    assert "驗證連結無效" in _required_str(body, "message")


async def _login(client: AsyncClient, *, username: str) -> Response:
    return await client.post(
        f"{_BASE}/auth/login",
        json={"username": username, "password": _PASSWORD, "turnstile_token": "dummy"},
    )


async def _refresh(client: AsyncClient, refresh_token: str) -> Response:
    return await client.post(
        f"{_BASE}/auth/refresh",
        json={"refresh_token": refresh_token},
    )


def _assert_token_pair(response: Response) -> TokenPair:
    data = _success_data(response)
    token_type = _required_str(data, "token_type")
    assert token_type == "bearer"
    return TokenPair(
        access_token=_required_str(data, "access_token"),
        refresh_token=_required_str(data, "refresh_token"),
        token_type=token_type,
    )


def _extract_token_from_verify_link(verify_link: str) -> str:
    values = parse_qs(urlparse(verify_link).query).get("token")
    assert values
    token = values[0]
    assert token
    return token


def _success_data(response: Response) -> dict[str, object]:
    assert response.status_code == 200
    body = _json_object(response)
    assert {key: body.get(key) for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    data = body.get("data")
    assert isinstance(data, dict)
    assert all(isinstance(key, str) for key in data)
    return cast(dict[str, object], data)


def _json_object(response: Response) -> dict[str, object]:
    body: object = response.json()
    assert isinstance(body, dict)
    assert all(isinstance(key, str) for key in body)
    return cast(dict[str, object], body)


def _required_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    assert isinstance(value, str)
    assert value
    return value
