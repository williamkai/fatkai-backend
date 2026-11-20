"""Resend client 的設定、同步 SDK 傳輸與錯誤轉譯。"""

import threading
import time
from unittest.mock import MagicMock, create_autospec

import pytest
import resend
from resend.exceptions import ResendError

from app.core.config import settings
from app.core.exceptions import EmailSendError
from app.integrations.resend.client import ResendClient

pytestmark = pytest.mark.unit


@pytest.fixture
def sdk_send(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(settings.RESEND, "api_key", "re_xxx")
    monkeypatch.setattr(settings.RESEND, "from_email", "noreply@example.com")
    send = create_autospec(resend.Emails.send, return_value={"id": "msg_1"})
    monkeypatch.setattr(resend.Emails, "send", send)
    monkeypatch.setattr(resend, "api_key", None)
    return send


async def test_send_email_given_configured_will_send_plain_values_in_thread_and_return_id(sdk_send: MagicMock) -> None:
    main_thread = threading.get_ident()
    threads: list[int] = []

    def send(_params: object) -> dict[str, str]:
        threads.append(threading.get_ident())
        return {"id": "msg_1"}

    sdk_send.side_effect = send
    client = ResendClient()
    result = await client.send_email(recipient="user@example.com", subject="主旨", html="<p>內容</p>")

    assert client.is_configured is True
    assert client.from_email == "noreply@example.com"
    assert result == "msg_1"
    assert resend.api_key == "re_xxx"
    sdk_send.assert_called_once_with(
        {"from": "noreply@example.com", "to": "user@example.com", "subject": "主旨", "html": "<p>內容</p>"}
    )
    assert len(threads) == 1
    assert threads[0] != main_thread


@pytest.mark.parametrize("api_key,from_email", [(None, None), (None, "noreply@example.com"), ("re_xxx", None)])
async def test_send_email_given_missing_config_will_fail_without_sdk_call(
    sdk_send: MagicMock, monkeypatch: pytest.MonkeyPatch, api_key: str | None, from_email: str | None
) -> None:
    monkeypatch.setattr(settings.RESEND, "api_key", api_key)
    monkeypatch.setattr(settings.RESEND, "from_email", from_email)
    client = ResendClient()

    assert client.is_configured is False
    with pytest.raises(EmailSendError) as caught:
        await client.send_email(recipient="user@example.com", subject="主旨", html="<p>內容</p>")

    assert caught.value.message == "Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數"
    sdk_send.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("SDK_CANARY"),
        OSError("TRANSPORT_CANARY"),
        ResendError(422, "validation_error", "VENDOR_CANARY", "確認寄件網域"),
    ],
)
async def test_send_email_given_sdk_failure_will_raise_email_send_error_with_cause(
    sdk_send: MagicMock, error: Exception
) -> None:
    sdk_send.side_effect = error

    with pytest.raises(EmailSendError) as caught:
        await ResendClient().send_email(recipient="user@example.com", subject="主旨", html="<p>內容</p>")

    assert caught.value.__cause__ is error
    assert caught.value.code == "SYS_EMAIL_SEND_FAILED"
    assert caught.value.message == "驗證信寄送失敗，請稍後再試"
    assert "CANARY" not in caught.value.message


@pytest.mark.parametrize("response", [{}, {"other": "value"}, None])
async def test_send_email_given_response_without_id_will_return_empty_id(sdk_send: MagicMock, response: object) -> None:
    sdk_send.return_value = response

    result = await ResendClient().send_email(recipient="user@example.com", subject="主旨", html="<p>內容</p>")

    assert result == ""


async def test_send_email_given_sdk_hangs_will_raise_email_send_error_after_timeout(
    sdk_send: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.integrations.resend.client._RESEND_TIMEOUT_SECONDS", 0.01)

    def slow_send(_params: object) -> dict[str, str]:
        time.sleep(0.1)
        return {"id": "late"}

    sdk_send.side_effect = slow_send
    with pytest.raises(EmailSendError) as caught:
        await ResendClient().send_email(recipient="user@example.com", subject="主旨", html="<p>內容</p>")

    assert isinstance(caught.value.__cause__, TimeoutError)
    sdk_send.assert_called_once()
