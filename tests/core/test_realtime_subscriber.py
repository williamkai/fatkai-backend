# tests/core/test_realtime_subscriber.py
"""RealtimeSubscriber 單元測試（重連 supervisor 先前零測試覆蓋）。

同時驗證 `psubscribe` 移入 `try` 區塊後，即使訂閱本身失敗，
既有的 `finally`（`punsubscribe` + `aclose`）仍必須被呼叫，不會洩漏連線。
"""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from redis.asyncio import Redis
from redis.asyncio.client import PubSub

from app.core.realtime import subscriber as subscriber_module
from app.core.realtime._constants import FORCE_DISCONNECT_EVENT
from app.core.realtime.connection_manager import ConnectionManager
from app.core.realtime.subscriber import RealtimeSubscriber


class _FakePubSub:
    """模擬 redis.asyncio 的 PubSub：`listen()` 回傳可控制的訊息序列。"""

    def __init__(self, messages: list[dict[str, Any]] | None = None, psubscribe_error: Exception | None = None) -> None:
        self.psubscribe = AsyncMock(spec=PubSub.psubscribe, side_effect=psubscribe_error)
        self.punsubscribe = AsyncMock(spec=PubSub.punsubscribe)
        self.aclose = AsyncMock(spec=PubSub.aclose)
        self._messages = messages or []

    def listen(self) -> _FakePubSub:
        return self

    def __aiter__(self) -> _FakePubSub:
        self._iter = iter(self._messages)
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


def _subscriber(pubsub: _FakePubSub) -> tuple[RealtimeSubscriber, AsyncMock]:
    redis = AsyncMock(spec=Redis)
    connection_manager = AsyncMock(spec=ConnectionManager)
    subscriber = RealtimeSubscriber(redis, connection_manager, "chat:*")
    subscriber._redis.pubsub = lambda: pubsub  # type: ignore[method-assign]
    return subscriber, connection_manager


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_once_given_psubscribe_fails_will_still_cleanup_and_propagate() -> None:
    """psubscribe 本身拋例外時，finally 的 punsubscribe／aclose 仍要被呼叫，不洩漏連線。"""
    pubsub = _FakePubSub(psubscribe_error=ConnectionError("redis 中斷"))
    subscriber, _connection_manager = _subscriber(pubsub)

    with pytest.raises(ConnectionError, match="redis 中斷"):
        await subscriber._listen_once()

    pubsub.punsubscribe.assert_awaited_once_with("chat:*")
    pubsub.aclose.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_once_given_normal_completion_will_cleanup() -> None:
    """正常結束（訊息序列耗盡）時，psubscribe 成功且 finally 清理仍會執行一次。"""
    pmessage = {"type": "pmessage", "channel": "chat:1", "data": '{"foo": "bar"}'}
    pubsub = _FakePubSub(messages=[{"type": "psubscribe", "channel": "chat:*", "data": 1}, pmessage])
    subscriber, connection_manager = _subscriber(pubsub)

    await subscriber._listen_once()

    pubsub.psubscribe.assert_awaited_once_with("chat:*")
    pubsub.punsubscribe.assert_awaited_once_with("chat:*")
    pubsub.aclose.assert_awaited_once()
    connection_manager.broadcast_local.assert_awaited_once_with(
        "chat:1", pmessage["data"], recipient_guard=None, revoked_close_code=1008
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_cancelled_error_will_propagate_not_swallow(monkeypatch: pytest.MonkeyPatch) -> None:
    """重連 supervisor：CancelledError 是正常關閉流程的訊號，不可被 `except Exception` 吞掉。"""
    subscriber, _connection_manager = _subscriber(_FakePubSub())
    subscriber._listen_once = AsyncMock(side_effect=asyncio.CancelledError())  # type: ignore[method-assign]
    sleep_mock = AsyncMock(spec=asyncio.sleep)
    monkeypatch.setattr(asyncio, "sleep", sleep_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    sleep_mock.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_unexpected_exception_will_backoff_then_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """重連 supervisor：非預期例外觸發 backoff 後重試 `_listen_once`，直到之後乾淨地被取消為止。"""
    subscriber, _connection_manager = _subscriber(_FakePubSub())
    listen_once_mock = AsyncMock(side_effect=[ConnectionError("redis 中斷"), asyncio.CancelledError()])
    subscriber._listen_once = listen_once_mock  # type: ignore[method-assign]
    sleep_mock = AsyncMock(spec=asyncio.sleep)
    monkeypatch.setattr(asyncio, "sleep", sleep_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    assert listen_once_mock.await_count == 2
    sleep_mock.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_failures_below_alert_threshold_will_only_warn(monkeypatch: pytest.MonkeyPatch) -> None:
    """降噪：未達 _ALERT_AFTER_CONSECUTIVE_FAILURES 門檻的斷線只留本機 warning，不送 Sentry（logger.exception）。"""
    subscriber, _connection_manager = _subscriber(_FakePubSub())
    listen_once_mock = AsyncMock(
        side_effect=[ConnectionError("redis 中斷"), ConnectionError("redis 中斷"), asyncio.CancelledError()]
    )
    subscriber._listen_once = listen_once_mock  # type: ignore[method-assign]
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    warning_mock = Mock()
    exception_mock = Mock()
    monkeypatch.setattr(subscriber_module.logger, "warning", warning_mock)
    monkeypatch.setattr(subscriber_module.logger, "exception", exception_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    assert warning_mock.call_count == 2
    exception_mock.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_failures_reach_alert_threshold_will_escalate_to_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """降噪：連續失敗到第 3 次才真正升級成 logger.exception 告警，不漏掉持續性的問題。"""
    subscriber, _connection_manager = _subscriber(_FakePubSub())
    listen_once_mock = AsyncMock(
        side_effect=[
            ConnectionError("redis 中斷"),
            ConnectionError("redis 中斷"),
            ConnectionError("redis 中斷"),
            asyncio.CancelledError(),
        ]
    )
    subscriber._listen_once = listen_once_mock  # type: ignore[method-assign]
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    warning_mock = Mock()
    exception_mock = Mock()
    monkeypatch.setattr(subscriber_module.logger, "warning", warning_mock)
    monkeypatch.setattr(subscriber_module.logger, "exception", exception_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    assert warning_mock.call_count == 2
    exception_mock.assert_called_once()


class _FlappingPubSub(_FakePubSub):
    """psubscribe 成功但 listen 立刻中斷：模擬反覆短暫連線的不穩定 Redis。"""

    async def __anext__(self) -> dict[str, Any]:
        raise ConnectionError("listen 中斷")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_flapping_connection_will_still_reach_alert_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """每次 psubscribe 成功後立刻 listen 失敗，不可因「訂閱成功」就把失敗計數歸零而永遠不告警。"""
    subscriber, _connection_manager = _subscriber(_FlappingPubSub())
    sleeps = 0

    async def fake_sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    exception_mock = Mock()
    monkeypatch.setattr(subscriber_module.logger, "warning", Mock())
    monkeypatch.setattr(subscriber_module.logger, "exception", exception_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    exception_mock.assert_called_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_listen_given_connection_was_stable_before_failure_will_restart_failure_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """連線穩定運作超過門檻後才中斷（例如發版換網路），失敗計數重新從第 1 次算起。"""
    subscriber, _connection_manager = _subscriber(_FlappingPubSub())
    subscriber._consecutive_failures = 2
    subscriber._stable_after_seconds = 0.0
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError))
    warning_mock = Mock()
    exception_mock = Mock()
    monkeypatch.setattr(subscriber_module.logger, "warning", warning_mock)
    monkeypatch.setattr(subscriber_module.logger, "exception", exception_mock)

    with pytest.raises(asyncio.CancelledError):
        await subscriber._listen()

    warning_mock.assert_called_once()
    exception_mock.assert_not_called()
    assert subscriber._consecutive_failures == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_dispatch_given_force_disconnect_with_user_id_will_disconnect_user() -> None:
    subscriber, connection_manager = _subscriber(_FakePubSub())
    raw = f'{{"event": "{FORCE_DISCONNECT_EVENT}", "data": {{"user_id": 7, "code": 4001}}}}'

    await subscriber._dispatch("chat:1", raw)

    connection_manager.disconnect_user.assert_awaited_once_with("chat:1", 7, code=4001)
    connection_manager.disconnect_room.assert_not_awaited()
    connection_manager.broadcast_local.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_dispatch_given_force_disconnect_without_user_id_will_disconnect_room() -> None:
    subscriber, connection_manager = _subscriber(_FakePubSub())
    raw = f'{{"event": "{FORCE_DISCONNECT_EVENT}", "data": {{"code": 4002}}}}'

    await subscriber._dispatch("chat:1", raw)

    connection_manager.disconnect_room.assert_awaited_once_with("chat:1", code=4002)
    connection_manager.broadcast_local.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_dispatch_given_normal_message_will_broadcast_local() -> None:
    subscriber, connection_manager = _subscriber(_FakePubSub())

    await subscriber._dispatch("chat:1", '{"type": "message", "id": 1}')

    connection_manager.broadcast_local.assert_awaited_once_with(
        "chat:1", '{"type": "message", "id": 1}', recipient_guard=None, revoked_close_code=1008
    )


@pytest.mark.unit
def test_try_parse_given_invalid_json_will_return_none() -> None:
    assert RealtimeSubscriber._try_parse("not json") is None


@pytest.mark.unit
def test_try_parse_given_non_object_json_will_return_none() -> None:
    assert RealtimeSubscriber._try_parse("[1, 2]") is None
    assert RealtimeSubscriber._try_parse("123") is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_dispatch_given_top_level_json_array_will_broadcast_local_without_error() -> None:
    subscriber, connection_manager = _subscriber(_FakePubSub())

    await subscriber._dispatch("chat:1", "[1, 2]")

    connection_manager.broadcast_local.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data_json",
    ['"oops"', "null", '{"user_id": 7}', '{"user_id": "7", "code": 4001}', '{"user_id": 7, "code": "4001"}'],
)
async def test_dispatch_given_malformed_force_disconnect_will_ignore_without_broadcast(data_json: str) -> None:
    subscriber, connection_manager = _subscriber(_FakePubSub())
    raw = f'{{"event": "{FORCE_DISCONNECT_EVENT}", "data": {data_json}}}'

    await subscriber._dispatch("chat:1", raw)

    connection_manager.disconnect_user.assert_not_awaited()
    connection_manager.disconnect_room.assert_not_awaited()
    connection_manager.broadcast_local.assert_not_awaited()


class _BlockingPubSub(_FakePubSub):
    """listen() 永遠等待下一則訊息，模擬正常運作中的訂閱；punsubscribe 在清理時失敗。"""

    def __init__(self) -> None:
        super().__init__()
        self.punsubscribe = AsyncMock(side_effect=ConnectionError("redis 已斷線"))

    async def __anext__(self) -> dict[str, Any]:
        await asyncio.Event().wait()
        raise StopAsyncIteration


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stop_given_punsubscribe_fails_during_cancel_will_finish_without_reconnect() -> None:
    """關閉時清理失敗的例外取代了取消訊號，stop() 仍須完成、aclose 仍被呼叫，且不重新訂閱。"""
    pubsub = _BlockingPubSub()
    subscriber, _connection_manager = _subscriber(pubsub)
    subscriber.start()
    for _ in range(3):
        await asyncio.sleep(0)

    await asyncio.wait_for(subscriber.stop(), timeout=1)

    pubsub.aclose.assert_awaited_once()
    pubsub.psubscribe.assert_awaited_once_with("chat:*")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_dispatch_given_recipient_guard_will_forward_guard_and_close_code_to_broadcast() -> None:
    """一般事件投遞時要把 recipient_guard 與撤權 close code 交給 ConnectionManager。"""
    connection_manager = AsyncMock(spec=ConnectionManager)
    guard = AsyncMock(return_value=set())
    subscriber = RealtimeSubscriber(
        AsyncMock(spec=Redis), connection_manager, "chat:*:events", recipient_guard=guard, revoked_close_code=4001
    )

    await subscriber._dispatch("chat:1:events", '{"event":"message.created","data":{}}')

    connection_manager.broadcast_local.assert_awaited_once_with(
        "chat:1:events",
        '{"event":"message.created","data":{}}',
        recipient_guard=guard,
        revoked_close_code=4001,
    )
