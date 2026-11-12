from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient

from app.api.dependencies.providers.services import get_email_sender
from app.core.config import settings
from app.core.exceptions import EmailSendError
from app.features.auth.schemas.admin_schema import AdminTestEmailResult
from app.features.auth.services import ResendEmailSender
from app.shared.constants import ModuleCode
from app.utils.date_utils import now_utc
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_TEST_SEND = f"{settings.API_V1_STR}/admin/email/test-send"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


class _StubEmailSender(ResendEmailSender):
    """測試用假 Sender：不打真的 Resend，依建構參數回傳成功或拋錯。"""

    def __init__(self, *, to_raise: Exception | None = None) -> None:
        self.to_raise = to_raise
        self.captured_to_email: str | None = None
        self.send_count = 0

    async def send_test_email(self, to_email: str) -> AdminTestEmailResult:
        self.captured_to_email = to_email
        self.send_count += 1
        if self.to_raise is not None:
            raise self.to_raise
        return AdminTestEmailResult(
            to_email=to_email,
            from_email="noreply@example.com",
            provider_message_id="msg_stub_1",
            sent_at=now_utc(),
        )


def _override_email_sender(app: FastAPI, sender: ResendEmailSender) -> None:
    app.dependency_overrides[get_email_sender] = lambda: sender


@pytest_asyncio.fixture(loop_scope="session")
async def restore_email_sender_override(transactional_app: FastAPI) -> AsyncIterator[None]:
    """測試結束後還原既有 dependency override，避免污染其他測試。"""
    previous_override = transactional_app.dependency_overrides.get(get_email_sender)
    try:
        yield
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(get_email_sender, None)
        else:
            transactional_app.dependency_overrides[get_email_sender] = previous_override


async def test_test_send_given_regular_user_will_reject_with_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_TEST_SEND, headers=headers, json={"to_email": "hacker@example.com"})

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_test_send_given_admin_and_provider_ok_will_return_send_result(
    async_client: AsyncClient,
    transactional_app: FastAPI,
    restore_email_sender_override: None,
) -> None:
    stub_sender = _StubEmailSender()
    _override_email_sender(transactional_app, stub_sender)
    headers = auth_headers(await _admin_login(async_client))

    response = await async_client.post(_TEST_SEND, headers=headers, json={"to_email": "admin-test@example.com"})

    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["data"]["to_email"] == "admin-test@example.com"
    assert body["data"]["from_email"] == "noreply@example.com"
    assert body["data"]["provider_message_id"] == "msg_stub_1"
    assert body["data"]["sent_at"]
    assert stub_sender.captured_to_email == "admin-test@example.com"


async def test_test_send_given_provider_not_configured_will_return_500_without_leaking_default_message(
    async_client: AsyncClient,
    transactional_app: FastAPI,
    restore_email_sender_override: None,
) -> None:
    stub_sender = _StubEmailSender(
        to_raise=EmailSendError(message="Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數")
    )
    _override_email_sender(transactional_app, stub_sender)
    headers = auth_headers(await _admin_login(async_client))

    response = await async_client.post(_TEST_SEND, headers=headers, json={"to_email": "admin-test@example.com"})

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "SYS_EMAIL_SEND_FAILED"
    assert "尚未設定" in body["message"]


async def test_test_send_given_invalid_email_will_return_422(
    async_client: AsyncClient,
) -> None:
    headers = auth_headers(await _admin_login(async_client))

    response = await async_client.post(_TEST_SEND, headers=headers, json={"to_email": "not-an-email"})

    assert response.status_code == 422


async def test_test_send_given_too_many_requests_will_return_429(
    async_client: AsyncClient,
    transactional_app: FastAPI,
    restore_email_sender_override: None,
) -> None:
    sender = _StubEmailSender()
    _override_email_sender(transactional_app, sender)
    headers = auth_headers(await _admin_login(async_client))
    limit = settings.RATE_LIMIT.admin_test_email_times

    responses = [
        await async_client.post(_TEST_SEND, headers=headers, json={"to_email": "admin-test@example.com"})
        for _ in range(limit + 1)
    ]

    assert [response.status_code for response in responses[:limit]] == [200] * limit
    assert responses[-1].status_code == 429
    assert responses[-1].json()["code"] == "RATE_LIMIT_EXCEEDED"
    # 429 的請求不得產生寄信副作用
    assert sender.send_count == limit


async def _admin_login(client: AsyncClient) -> str:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return token
