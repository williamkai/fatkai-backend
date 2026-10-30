# tests/services/test_image_transform_result_consumer.py
"""ImageTransformResultConsumer 單元測試：殘留輸出檔清除、取消／PEL 與錯誤處理邊界。"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.image_transform import result_consumer
from app.features.image_transform.result_consumer import ImageTransformResultConsumer
from app.features.image_transform.services import ImageTransformService


def _redis_mock() -> AsyncMock:
    redis = AsyncMock(spec=Redis)
    # redis-py 的 xack／xgroup_* 為同步簽名（回傳 Awaitable），spec 後不會自動成為 AsyncMock，需明確指定
    redis.xack = AsyncMock()
    redis.xgroup_create = AsyncMock()
    redis.xgroup_delconsumer = AsyncMock()
    return redis


def _patch_service(monkeypatch: pytest.MonkeyPatch, service: AsyncMock) -> None:
    session_cm = MagicMock()  # async context manager 替身，無對應真實類別可 spec
    session_cm.__aenter__ = AsyncMock(return_value=MagicMock(spec=AsyncSession))
    session_cm.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(result_consumer, "AsyncSessionLocal", MagicMock(return_value=session_cm))
    monkeypatch.setattr(result_consumer, "_build_service", MagicMock(return_value=service))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_if_due_given_interval_not_elapsed_will_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    service = AsyncMock(spec=ImageTransformService)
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
    service = AsyncMock(spec=ImageTransformService)
    service.purge_unregistered_outputs.side_effect = OSError("uploads unreadable")
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._purge_unregistered_if_due()  # 不應拋出

    service.purge_unregistered_outputs.assert_awaited_once()


def _consumer_with_redis(monkeypatch: pytest.MonkeyPatch) -> tuple[ImageTransformResultConsumer, AsyncMock, list[str]]:
    consumer = ImageTransformResultConsumer()
    redis = _redis_mock()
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
    """重啟後先以 id 0 讀回自己未確認的訊息並處理，直到沒有為止。"""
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
    """停止時仍有 pending 就不能 DELCONSUMER，否則未處理的結果會被丟棄。"""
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
    """已停止的舊 process 閒置過久的 pending 由存活的 consumer 認領處理；間隔未到不重複掃。"""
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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_entries_given_cancelled_during_handle_will_not_ack_and_leave_entry_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """處理中被取消（shutdown）時不可 XACK，訊息留在 PEL，由下次啟動 drain 或他人認領。"""
    consumer, redis, _ = _consumer_with_redis(monkeypatch)
    monkeypatch.setattr(consumer, "_handle_entry", AsyncMock(side_effect=asyncio.CancelledError))

    with pytest.raises(asyncio.CancelledError):
        await consumer._process_entries([("1-0", {"payload": "a"}), ("2-0", {"payload": "b"})])

    redis.xack.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_process_entries_given_second_entry_cancelled_will_only_ack_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    consumer, redis, _ = _consumer_with_redis(monkeypatch)
    monkeypatch.setattr(consumer, "_handle_entry", AsyncMock(side_effect=[None, asyncio.CancelledError]))

    with pytest.raises(asyncio.CancelledError):
        await consumer._process_entries([("1-0", {"payload": "a"}), ("2-0", {"payload": "b"})])

    assert [call.args[-1] for call in redis.xack.await_args_list] == ["1-0"]


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [{}, {"payload": "not-json"}, {"payload": '{"version": 2, "job_id": 1, "status": "succeeded"}'}],
    ids=["missing_field", "invalid_json", "unsupported_version"],
)
async def test_handle_entry_given_malformed_message_will_skip_without_touching_service(
    monkeypatch: pytest.MonkeyPatch, fields: dict[str, str]
) -> None:
    """格式錯誤的訊息只略過（交由逾時掃描收斂），不呼叫 Service、不拋出而阻塞整個迴圈。"""
    service = AsyncMock(spec=ImageTransformService)
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()

    await consumer._handle_entry(fields)

    service.apply_result.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_apply_result_fails_will_swallow_and_allow_ack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回寫失敗只記錄；訊息仍會被 XACK，Job 由逾時掃描標記 failed，避免毒訊息無限重送。"""
    service = AsyncMock(spec=ImageTransformService)
    service.apply_result.side_effect = RuntimeError("db down")
    _patch_service(monkeypatch, service)
    consumer = ImageTransformResultConsumer()
    consumer._redis = _redis_mock()
    payload = '{"version": 1, "job_id": 7, "status": "succeeded", "output_filename": "a.png"}'

    await consumer._process_entries([("1-0", {"payload": payload})])

    service.apply_result.assert_awaited_once()
    consumer._redis.xack.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_run_given_redis_error_will_sleep_and_restart_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis 短暫異常時 supervisor 不終止，等待後重新建立 group 並繼續。"""
    consumer, redis, _ = _consumer_with_redis(monkeypatch)
    redis.xreadgroup = AsyncMock(side_effect=[RedisError("conn lost"), asyncio.CancelledError])
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(result_consumer.asyncio, "sleep", fake_sleep)

    with pytest.raises(asyncio.CancelledError):
        await consumer._run()

    assert sleeps == [result_consumer._RETRY_DELAY_SECONDS]
    assert redis.xgroup_create.await_count == 2  # 重試後重新確保 group 存在
