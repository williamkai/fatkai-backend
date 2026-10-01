# tests/services/test_image_transform_result_consumer.py
"""ImageTransformResultConsumer 單元測試：殘留輸出檔的定期清除（M-013）。"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.image_transform import result_consumer
from app.features.image_transform.result_consumer import ImageTransformResultConsumer


def _patch_service(monkeypatch: pytest.MonkeyPatch, service: AsyncMock) -> None:
    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=MagicMock())
    session_cm.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(result_consumer, "AsyncSessionLocal", MagicMock(return_value=session_cm))
    monkeypatch.setattr(result_consumer, "_build_service", MagicMock(return_value=service))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_if_due_given_interval_not_elapsed_will_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    service = AsyncMock()
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._purge_unregistered_if_due()  # 第一次：到期，執行
    await consumer._purge_unregistered_if_due()  # 間隔未到：略過

    service.purge_unregistered_outputs.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_if_due_given_failure_will_swallow_and_not_break_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AsyncMock()
    service.purge_unregistered_outputs = AsyncMock(side_effect=OSError("uploads unreadable"))
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._purge_unregistered_if_due()  # 不應拋出

    service.purge_unregistered_outputs.assert_awaited_once()


def _consumer_with_redis(monkeypatch: pytest.MonkeyPatch) -> tuple[ImageTransformResultConsumer, AsyncMock, list[str]]:
    consumer = ImageTransformResultConsumer()
    redis = AsyncMock()
    consumer._redis = redis
    handled: list[str] = []

    async def handle(fields: dict[str, str]) -> None:
        handled.append(fields["payload"])

    monkeypatch.setattr(consumer, "_handle_entry", handle)
    return consumer, redis, handled


@pytest.mark.unit
@pytest.mark.asyncio
async def test_drain_own_pending_given_unacked_entries_will_process_and_ack_until_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S7：重啟後先以 id 0 讀回自己未確認的訊息並處理，直到沒有為止。"""
    consumer, redis, handled = _consumer_with_redis(monkeypatch)
    redis.xreadgroup = AsyncMock(
        side_effect=[
            [["stream", [("1-0", {"payload": "a"}), ("2-0", {"payload": "b"})]]],
            [["stream", []]],
        ]
    )

    await consumer._drain_own_pending()

    assert handled == ["a", "b"]
    assert [call.args[-1] for call in redis.xack.await_args_list] == ["1-0", "2-0"]
    assert redis.xreadgroup.await_args_list[0].args[2] == {result_consumer.RESULT_STREAM: "0"}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_consumer_given_pending_messages_will_keep_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    """S7：停止時仍有 pending 就不能 DELCONSUMER，否則未處理的結果會被丟棄。"""
    consumer, redis, _ = _consumer_with_redis(monkeypatch)
    redis.xinfo_consumers = AsyncMock(return_value=[{"name": consumer._consumer_name, "pending": 3}])

    await consumer._remove_consumer()

    redis.xgroup_delconsumer.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_consumer_given_no_pending_will_delete_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    consumer, redis, _ = _consumer_with_redis(monkeypatch)
    redis.xinfo_consumers = AsyncMock(return_value=[{"name": consumer._consumer_name, "pending": 0}])

    await consumer._remove_consumer()

    redis.xgroup_delconsumer.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reclaim_stale_pending_given_orphaned_entries_will_claim_process_and_ack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S7：已停止的舊 process 閒置過久的 pending 由存活的 consumer 認領處理；間隔未到不重複掃。"""
    consumer, redis, handled = _consumer_with_redis(monkeypatch)
    redis.xautoclaim = AsyncMock(
        side_effect=[
            ["5-0", [("3-0", {"payload": "x"})], []],
            ["0-0", [("5-0", {"payload": "y"})], []],
        ]
    )

    await consumer._reclaim_stale_pending_if_due()
    await consumer._reclaim_stale_pending_if_due()  # 間隔未到：略過

    assert handled == ["x", "y"]
    assert [call.args[-1] for call in redis.xack.await_args_list] == ["3-0", "5-0"]
    assert redis.xautoclaim.await_count == 2
    assert redis.xautoclaim.await_args_list[0].kwargs["min_idle_time"] == result_consumer._PENDING_MIN_IDLE_MS
