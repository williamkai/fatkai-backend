"""ResendEmailSender 的信件文案、略過政策與結果時間。"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, PropertyMock

import pytest
from loguru import logger

from app.core.exceptions.types import EmailSendError
from app.features.auth.services.email_sender import ResendEmailSender
from app.integrations.resend.client import ResendClient

pytestmark = pytest.mark.unit


@pytest.fixture
def resend_client() -> AsyncMock:
    client = AsyncMock(spec=ResendClient)
    client.is_configured = True
    client.from_email = "noreply@example.com"
    client.send_email.return_value = "msg_1"
    return client


async def test_send_verification_email_given_no_resend_config_will_return_without_error(
    resend_client: AsyncMock,
) -> None:
    resend_client.is_configured = False

    await ResendEmailSender(resend_client).send_verification_email("a@example.com", "http://localhost/verify")

    resend_client.send_email.assert_not_called()


async def test_send_verification_email_given_no_resend_config_will_not_log_pii(resend_client: AsyncMock) -> None:
    resend_client.is_configured = False
    to_email = "a@example.com"
    verify_link = "http://localhost/verify?token=secret-token-xyz"
    messages: list[str] = []

    def sink(message: str) -> None:
        messages.append(message)

    handler_id = logger.add(sink, format="{message}")
    try:
        await ResendEmailSender(resend_client).send_verification_email(to_email, verify_link)
    finally:
        logger.remove(handler_id)

    log_text = "\n".join(messages)
    assert "not configured" in log_text.lower()
    assert to_email not in log_text
    assert verify_link not in log_text
    assert "secret-token-xyz" not in log_text


async def test_send_verification_email_given_config_ok_will_send_business_copy(resend_client: AsyncMock) -> None:
    to_addr = "user@example.com"
    link = "https://app.example/verify?token=abc"

    await ResendEmailSender(resend_client).send_verification_email(to_addr, link)

    resend_client.send_email.assert_awaited_once()
    arguments = resend_client.send_email.call_args.kwargs
    assert arguments["recipient"] == to_addr
    assert arguments["subject"] == "請確認你的信箱"
    assert link in arguments["html"]
    assert "設定您的登入密碼" in arguments["html"]


async def test_send_verification_email_given_client_failure_will_propagate_email_send_error(
    resend_client: AsyncMock,
) -> None:
    error = EmailSendError()
    resend_client.send_email.side_effect = error

    with pytest.raises(EmailSendError) as caught:
        await ResendEmailSender(resend_client).send_verification_email("d@example.com", "http://z/verify")

    assert caught.value is error


async def test_send_test_email_given_no_resend_config_will_raise_email_send_error(
    resend_client: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = EmailSendError(message="Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數")
    monkeypatch.setattr(type(resend_client), "from_email", PropertyMock(side_effect=error), raising=False)

    with pytest.raises(EmailSendError) as caught:
        await ResendEmailSender(resend_client).send_test_email("admin@example.com")

    assert caught.value is error
    resend_client.send_email.assert_not_called()


async def test_send_test_email_given_config_ok_will_send_business_copy_and_return_result(
    resend_client: AsyncMock,
) -> None:
    to_addr = "admin@example.com"

    result = await ResendEmailSender(resend_client).send_test_email(to_addr)

    resend_client.send_email.assert_awaited_once()
    arguments = resend_client.send_email.call_args.kwargs
    assert arguments["recipient"] == to_addr
    assert arguments["subject"] == "Fatkai 測試信件"
    assert "寄件人：noreply@example.com" in arguments["html"]
    assert "送出時間（UTC）" in arguments["html"]
    assert result.to_email == to_addr
    assert result.from_email == "noreply@example.com"
    assert result.provider_message_id == "msg_1"


async def test_send_test_email_given_client_failure_will_raise_test_email_error(resend_client: AsyncMock) -> None:
    error = EmailSendError()
    resend_client.send_email.side_effect = error

    with pytest.raises(EmailSendError) as caught:
        await ResendEmailSender(resend_client).send_test_email("admin@example.com")

    assert caught.value.__cause__ is error
    assert caught.value.message == "測試信寄送失敗，請確認 Resend 設定或稍後再試"


async def test_send_test_email_given_slow_provider_will_return_time_after_resend_accepts(
    resend_client: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    before_send = datetime(2026, 9, 28, 1, 0, 0, tzinfo=UTC)
    after_send = datetime(2026, 9, 28, 1, 0, 5, tzinfo=UTC)
    clock = iter([before_send, after_send])
    monkeypatch.setattr("app.features.auth.services.email_sender.now_utc", lambda: next(clock))

    result = await ResendEmailSender(resend_client).send_test_email("admin@example.com")

    assert result.sent_at == after_send


async def test_send_test_email_given_clock_reads_will_sample_accepted_time_after_resend_returns(
    resend_client: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    instants = iter([datetime(2026, 9, 28, 1, 0, 0, tzinfo=UTC), datetime(2026, 9, 28, 1, 0, 5, tzinfo=UTC)])

    def clock() -> datetime:
        events.append("clock")
        return next(instants)

    async def send_side_effect(**_kwargs: str) -> str:
        events.append("send")
        return "msg_1"

    resend_client.send_email.side_effect = send_side_effect
    monkeypatch.setattr("app.features.auth.services.email_sender.now_utc", clock)

    await ResendEmailSender(resend_client).send_test_email("admin@example.com")

    assert events == ["clock", "send", "clock"]
