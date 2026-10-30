# tests/services/test_email_sender.py
"""ResendEmailSender 單元測試。"""

import time
from datetime import UTC, datetime
from unittest.mock import MagicMock, create_autospec

import pytest
import resend
from loguru import logger

from app.core.exceptions.types import EmailSendError
from app.features.auth.services.email_sender import ResendEmailSender


def _patch_resend_ok(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """設定 RESEND 金鑰與寄件者，並 mock resend.Emails.send 為成功。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", "re_xxx")
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", "noreply@example.com")
    mock_send = create_autospec(resend.Emails.send, return_value={"id": "msg_1"})
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", mock_send)
    return mock_send


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_no_resend_config_will_return_without_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：未設定 api_key 與 from_email 時只記錄 log，不拋錯、不呼叫 Resend。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", None)
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", None)
    mock_send = create_autospec(resend.Emails.send)
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", mock_send)

    sender = ResendEmailSender()
    await sender.send_verification_email("a@example.com", "http://localhost/verify")

    mock_send.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_no_resend_config_will_not_log_pii(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：未設定 Resend 時 log 不得含 email 或 verify link。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", None)
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", None)

    to_email = "a@example.com"
    verify_link = "http://localhost/verify?token=secret-token-xyz"

    messages: list[str] = []

    def sink(message: str) -> None:
        messages.append(message)

    handler_id = logger.add(sink, format="{message}")
    try:
        sender = ResendEmailSender()
        await sender.send_verification_email(to_email, verify_link)
    finally:
        logger.remove(handler_id)

    log_text = "\n".join(messages)
    assert "skipped" in log_text.lower() or "not configured" in log_text.lower()
    assert to_email not in log_text
    assert verify_link not in log_text
    assert "secret-token-xyz" not in log_text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_missing_api_key_will_skip_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：僅有 from_email 而無 api_key 時不寄信、不呼叫 Resend。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", None)
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", "noreply@example.com")
    mock_send = create_autospec(resend.Emails.send)
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", mock_send)

    sender = ResendEmailSender()
    await sender.send_verification_email("b@example.com", "http://x/verify")

    mock_send.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_missing_from_email_will_skip_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：僅有 api_key 而無 from_email 時不寄信、不呼叫 Resend。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", "re_xxx")
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", None)
    mock_send = create_autospec(resend.Emails.send)
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", mock_send)

    sender = ResendEmailSender()
    await sender.send_verification_email("c@example.com", "http://y/verify")

    mock_send.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_config_ok_will_call_resend_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：api_key 與 from_email 皆設定時，以 to_thread 呼叫 resend.Emails.send。"""
    mock_send = _patch_resend_ok(monkeypatch)

    sender = ResendEmailSender()
    to_addr = "user@example.com"
    link = "https://app.example/verify?token=abc"
    await sender.send_verification_email(to_addr, link)

    mock_send.assert_called_once()
    call_kw = mock_send.call_args[0][0]
    assert call_kw["from"] == "noreply@example.com"
    assert call_kw["to"] == to_addr
    assert call_kw["subject"] == "請確認你的信箱"
    assert link in call_kw["html"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_resend_raises_will_raise_email_send_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_verification_email：Resend 拋例外時應包成 EmailSendError 並保留 cause。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", "re_xxx")
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", "noreply@example.com")
    boom = RuntimeError("resend down")
    monkeypatch.setattr(
        "app.features.auth.services.email_sender.resend.Emails.send",
        MagicMock(side_effect=boom),
    )

    sender = ResendEmailSender()
    with pytest.raises(EmailSendError) as exc_info:
        await sender.send_verification_email("d@example.com", "http://z/verify")

    assert exc_info.value.__cause__ is boom


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_test_email_given_no_resend_config_will_raise_email_send_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_test_email：未設定 api_key 或 from_email 時應直接拋錯，不靜默略過（測試信的目的就是確認設定）。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", None)
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", None)
    mock_send = create_autospec(resend.Emails.send)
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", mock_send)

    sender = ResendEmailSender()
    with pytest.raises(EmailSendError):
        await sender.send_test_email("admin@example.com")

    mock_send.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_test_email_given_config_ok_will_call_resend_send_and_return_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_test_email：設定齊全時應呼叫 Resend 寄信，並回傳含 provider_message_id 的結果。"""
    mock_send = _patch_resend_ok(monkeypatch)

    sender = ResendEmailSender()
    to_addr = "admin@example.com"
    result = await sender.send_test_email(to_addr)

    mock_send.assert_called_once()
    call_kw = mock_send.call_args[0][0]
    assert call_kw["from"] == "noreply@example.com"
    assert call_kw["to"] == to_addr
    assert call_kw["subject"] == "Fatkai 測試信件"

    assert result.to_email == to_addr
    assert result.from_email == "noreply@example.com"
    assert result.provider_message_id == "msg_1"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_test_email_given_resend_raises_will_raise_email_send_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_test_email：Resend 拋例外時應包成 EmailSendError 並保留 cause。"""
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.api_key", "re_xxx")
    monkeypatch.setattr("app.features.auth.services.email_sender.settings.RESEND.from_email", "noreply@example.com")
    boom = RuntimeError("resend down")
    monkeypatch.setattr(
        "app.features.auth.services.email_sender.resend.Emails.send",
        MagicMock(side_effect=boom),
    )

    sender = ResendEmailSender()
    with pytest.raises(EmailSendError) as exc_info:
        await sender.send_test_email("admin@example.com")

    assert exc_info.value.__cause__ is boom


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_test_email_given_slow_provider_will_return_time_after_resend_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """send_test_email：sent_at 為收到 Resend 成功回應後的時間，而非呼叫前。"""
    before_send = datetime(2026, 9, 28, 1, 0, 0, tzinfo=UTC)
    after_send = datetime(2026, 9, 28, 1, 0, 5, tzinfo=UTC)
    clock = iter([before_send, after_send])
    monkeypatch.setattr("app.features.auth.services.email_sender.now_utc", lambda: next(clock))
    _patch_resend_ok(monkeypatch)

    result = await ResendEmailSender().send_test_email("admin@example.com")

    assert result.sent_at == after_send


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_test_email_given_clock_reads_will_sample_accepted_time_after_resend_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以事件順序固定 accepted_at 必須在 Resend 成功返回之後才取樣（不只比對兩個時間值）。"""
    events: list[str] = []
    instants = iter([datetime(2026, 9, 28, 1, 0, 0, tzinfo=UTC), datetime(2026, 9, 28, 1, 0, 5, tzinfo=UTC)])

    def clock() -> datetime:
        events.append("clock")
        return next(instants)

    mock_send = _patch_resend_ok(monkeypatch)

    def send_side_effect(_params: object) -> dict[str, str]:
        events.append("send")
        return {"id": "msg_1"}

    mock_send.side_effect = send_side_effect
    monkeypatch.setattr("app.features.auth.services.email_sender.now_utc", clock)

    await ResendEmailSender().send_test_email("admin@example.com")

    assert events == ["clock", "send", "clock"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_verification_email_given_resend_hangs_will_raise_email_send_error_after_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resend 卡住時不得讓同步等待寄信的請求掛到 SDK 預設逾時：整體逾時後轉成 EmailSendError。"""
    _patch_resend_ok(monkeypatch)
    monkeypatch.setattr("app.features.auth.services.email_sender._RESEND_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr("app.features.auth.services.email_sender.resend.Emails.send", lambda _params: time.sleep(0.3))

    with pytest.raises(EmailSendError):
        await ResendEmailSender().send_verification_email("a@example.com", "http://localhost/verify")
