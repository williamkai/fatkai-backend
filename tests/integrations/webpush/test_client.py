"""Web Push client 的 VAPID 設定、pywebpush 傳輸與結果分類。"""

import asyncio
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException

from app.core.config import settings
from app.core.exceptions import NotificationNotConfiguredError
from app.integrations.webpush.client import WebPushClient, WebPushOutcome, WebPushResult

pytestmark = pytest.mark.unit

_ENDPOINT = "https://fcm.googleapis.com/fcm/send/a"
_SEND_PATH = "app.integrations.webpush.client.webpush_async"


@pytest.fixture(autouse=True)
def vapid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings.VAPID, "public_key", "pub")
    monkeypatch.setattr(settings.VAPID, "private_key", "priv")
    monkeypatch.setattr(settings.VAPID, "subject", "mailto:push@example.com")


async def _send() -> WebPushResult:
    return await WebPushClient().send(endpoint=_ENDPOINT, p256dh="p", auth="a", data='{"title":"t"}')


def _fail_with(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    async def fake_webpush_async(**_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(_SEND_PATH, fake_webpush_async)


async def test_send_given_configured_will_pass_subscription_vapid_and_timeout_and_return_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: list[dict[str, object]] = []

    async def fake_webpush_async(**kwargs: object) -> None:
        received.append(kwargs)

    monkeypatch.setattr(_SEND_PATH, fake_webpush_async)

    result = await _send()

    assert result == WebPushResult(WebPushOutcome.DELIVERED)
    assert received == [
        {
            "subscription_info": {"endpoint": _ENDPOINT, "keys": {"p256dh": "p", "auth": "a"}},
            "data": '{"title":"t"}',
            "vapid_private_key": "priv",
            "vapid_claims": {"sub": "mailto:push@example.com"},
            "timeout": 10,
        }
    ]


@pytest.mark.parametrize("public_key,private_key", [(None, None), ("pub", None), (None, "priv")])
async def test_send_given_missing_vapid_key_will_raise_without_sending(
    monkeypatch: pytest.MonkeyPatch, public_key: str | None, private_key: str | None
) -> None:
    monkeypatch.setattr(settings.VAPID, "public_key", public_key)
    monkeypatch.setattr(settings.VAPID, "private_key", private_key)
    _fail_with(monkeypatch, AssertionError("不應送出"))

    assert WebPushClient().is_configured is False
    with pytest.raises(NotificationNotConfiguredError):
        await _send()


@pytest.mark.parametrize("status", [404, 410])
async def test_send_given_push_service_reports_gone_will_return_expired(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    _fail_with(monkeypatch, WebPushException("gone", response=SimpleNamespace(status=status)))

    assert await _send() == WebPushResult(WebPushOutcome.EXPIRED, status)


@pytest.mark.parametrize("status", [400, 429, 500])
async def test_send_given_other_error_status_will_return_rejected_with_status(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    _fail_with(monkeypatch, WebPushException("failed", response=SimpleNamespace(status=status)))

    assert await _send() == WebPushResult(WebPushOutcome.REJECTED, status)


async def test_send_given_vendor_error_without_response_will_return_rejected_without_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_with(monkeypatch, WebPushException("no response"))

    assert await _send() == WebPushResult(WebPushOutcome.REJECTED)


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionRefusedError(), ValueError("bad key")])
async def test_send_given_transport_or_encryption_failure_will_return_failed(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _fail_with(monkeypatch, error)

    assert await _send() == WebPushResult(WebPushOutcome.FAILED)


async def test_send_given_push_service_hangs_will_return_failed_after_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.integrations.webpush.client._PUSH_TIMEOUT_SECONDS", 0.01)

    async def fake_webpush_async(**_kwargs: object) -> None:
        await asyncio.sleep(1)

    monkeypatch.setattr(_SEND_PATH, fake_webpush_async)

    assert await _send() == WebPushResult(WebPushOutcome.FAILED)
