# tests/workers/test_image_toon_consumer.py
"""image_toon consumer 單元測試：單筆 Job 執行期限。Redis 以 mock 取代，不載入 torch。"""

import asyncio
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError

from workers.image_toon import consumer
from workers.image_toon.config import WorkerSettings
from workers.image_toon.contract import (
    DEAD_LETTER_STREAM,
    JOB_STREAM,
    PAYLOAD_FIELD,
    RESULT_STREAM,
    STREAM_MAXLEN,
    ResultMessageV1,
)

_JOB_JSON = (
    '{"version":2,"job_id":7,"source_filename":"' + "a" * 32 + '.png","params":'
    '{"base_model":"toon.safetensors","prompt":"p","strength":0.35,"steps":20,"guidance_scale":8.0,"seed":1}}'
)


def _settings(tmp_path: Path, timeout: int = 60) -> WorkerSettings:
    return WorkerSettings(
        heartbeat_path=tmp_path / "hb", uploads_dir=tmp_path, job_timeout_seconds=timeout, block_ms=100
    )


def _redis() -> AsyncMock:
    redis = AsyncMock(spec=Redis)
    # redis-py 的 xadd／xack 為同步簽名（回傳 Awaitable），spec 後不會自動成為 AsyncMock，需明確指定
    redis.xadd = AsyncMock()
    redis.xack = AsyncMock()
    return redis


# ToonRenderer 匯入 diffusers／torch，預設環境沒有；測試中 renderer 不會被呼叫，故以無 spec 的 MagicMock 佔位
def _renderer() -> MagicMock:
    return MagicMock()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_await_with_heartbeat_given_work_exceeds_deadline_will_raise_job_timeout(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.job_timeout_seconds = 0.05  # type: ignore[assignment]  # 測試用：縮短期限以免真的等 60 秒
    release = threading.Event()

    with pytest.raises(consumer.JobTimeoutError):
        await consumer._await_with_heartbeat(asyncio.to_thread(release.wait, 5), settings)

    release.set()
    await asyncio.sleep(0.05)  # 讓卡住的 thread 收尾，避免測試留下未完成的工作


@pytest.mark.unit
@pytest.mark.asyncio
async def test_await_with_heartbeat_given_work_finishes_in_time_will_return_result(tmp_path: Path) -> None:
    result = await consumer._await_with_heartbeat(asyncio.to_thread(lambda: "done"), _settings(tmp_path))

    assert result == "done"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_job_hangs_will_report_failed_ack_and_terminate_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Job 超過執行期限時，回報 failed、ACK 該筆訊息，再終止整個 Worker 進程讓 Docker 重啟。"""
    redis = _redis()
    terminate = MagicMock()  # 純 callback 替身（取代 _terminate_process）
    monkeypatch.setattr(consumer, "_terminate_process", terminate)
    monkeypatch.setattr(consumer, "_await_with_heartbeat", AsyncMock(side_effect=consumer.JobTimeoutError()))
    monkeypatch.setattr(consumer.asyncio, "to_thread", MagicMock())  # 刻意不 spec：避免產生未 await 協程

    await consumer._handle_entry(redis, _settings(tmp_path), _renderer(), "1-0", {PAYLOAD_FIELD: _JOB_JSON})

    failed = [
        ResultMessageV1.model_validate_json(call.args[1][PAYLOAD_FIELD])
        for call in redis.xadd.await_args_list
        if call.args[0] == RESULT_STREAM
    ]
    assert [r.status for r in failed] == ["started", "failed"]
    assert failed[-1].job_id == 7
    redis.xack.assert_awaited_once_with(JOB_STREAM, "image_toon_workers", "1-0")
    terminate.assert_called_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_job_hangs_and_redis_down_will_still_terminate_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """通知失敗（Redis 也斷線）不能擋住終止；Job 仍受 API 端逾時保護。"""
    redis = _redis()
    redis.xadd = AsyncMock(side_effect=RedisError("down"))
    redis.xack = AsyncMock(side_effect=RedisError("down"))
    terminate = MagicMock()  # 純 callback 替身（取代 _terminate_process）
    monkeypatch.setattr(consumer, "_terminate_process", terminate)
    monkeypatch.setattr(consumer, "_await_with_heartbeat", AsyncMock(side_effect=consumer.JobTimeoutError()))
    monkeypatch.setattr(consumer.asyncio, "to_thread", MagicMock())  # 刻意不 spec：避免產生未 await 協程

    await consumer._handle_entry(redis, _settings(tmp_path), _renderer(), "1-0", {PAYLOAD_FIELD: _JOB_JSON})

    terminate.assert_called_once()


def _ok_result_job(monkeypatch: pytest.MonkeyPatch, output: str) -> None:
    result = ResultMessageV1(job_id=7, status="succeeded", output_filename=output)
    monkeypatch.setattr(consumer, "_await_with_heartbeat", AsyncMock(return_value=result))
    monkeypatch.setattr(consumer.asyncio, "to_thread", MagicMock())  # 同上：刻意不 spec


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_result_xadd_fails_then_recovers_will_retry_and_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """結果 XADD 短暫失敗時重送，成功後正常 ACK，輸出檔保留。"""
    output = "b" * 32 + ".webp"
    (tmp_path / output).write_bytes(b"x")
    _ok_result_job(monkeypatch, output)
    monkeypatch.setattr(consumer.asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    redis = _redis()
    redis.xadd.side_effect = [None, RedisError("down"), None]  # started 成功、結果第 1 次失敗、第 2 次成功

    await consumer._handle_entry(redis, _settings(tmp_path), _renderer(), "1-0", {PAYLOAD_FIELD: _JOB_JSON})

    redis.xack.assert_awaited_once()
    assert (tmp_path / output).exists()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_result_xadd_keeps_failing_will_keep_output_and_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """結果一直送不出去時，XADD 可能其實已被接受（API 已登記該檔），不得刪除輸出檔；錯誤往外拋讓容器重啟。"""
    output = "b" * 32 + ".webp"
    (tmp_path / output).write_bytes(b"x")
    _ok_result_job(monkeypatch, output)
    monkeypatch.setattr(consumer.asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    redis = _redis()
    redis.xadd.side_effect = [None, RedisError("down"), RedisError("down"), RedisError("down")]

    with pytest.raises(RedisError):
        await consumer._handle_entry(redis, _settings(tmp_path), _renderer(), "1-0", {PAYLOAD_FIELD: _JOB_JSON})

    assert (tmp_path / output).exists()
    redis.xack.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_handle_entry_given_unparseable_job_will_trim_dead_letter_stream(tmp_path: Path) -> None:
    """dead-letter 寫入需帶近似 maxlen，避免 Stream 無限成長。"""
    redis = _redis()

    await consumer._handle_entry(redis, _settings(tmp_path), _renderer(), "1-0", {PAYLOAD_FIELD: "not-json"})

    assert redis.xadd.await_args.args[0] == DEAD_LETTER_STREAM
    assert redis.xadd.await_args.kwargs == {"maxlen": STREAM_MAXLEN, "approximate": True}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_report_started_given_job_will_trim_result_stream(tmp_path: Path) -> None:
    """結果 Stream 寫入需帶近似 maxlen。"""
    redis = _redis()

    await consumer._report_started(redis, 7)

    assert redis.xadd.await_args.args[0] == RESULT_STREAM
    assert redis.xadd.await_args.kwargs == {"maxlen": STREAM_MAXLEN, "approximate": True}
