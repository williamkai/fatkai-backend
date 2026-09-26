import asyncio
import logging
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from redis.typing import XReadGroupResponse

from workers.image_toon.config import WorkerSettings
from workers.image_toon.contract import (
    DEAD_LETTER_STREAM,
    JOB_STREAM,
    PAYLOAD_FIELD,
    RESULT_STREAM,
    JobMessageV2,
    ResultMessageV1,
)
from workers.image_toon.pipeline import process_job
from workers.image_toon.renderer import ToonRenderer

logger = logging.getLogger(__name__)


async def ensure_consumer_group(redis: Redis, settings: WorkerSettings) -> None:
    """建立 consumer group（Stream 不存在時一併建立）；group 已存在屬正常狀況。"""
    try:
        await redis.xgroup_create(JOB_STREAM, settings.consumer_group, id="0", mkstream=True)
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


async def run_consumer(redis: Redis, settings: WorkerSettings, renderer: ToonRenderer, stop: asyncio.Event) -> None:
    """一次取一筆 job 依序處理，直到收到停止訊號。

    處理中發生未預期例外會直接往外拋讓容器重啟；該筆訊息未 XACK，會留在 pending list。
    TODO：之後加上 XAUTOCLAIM 回收 pending 訊息與最大重試次數。
    """
    while not stop.is_set():
        _touch_heartbeat(settings.heartbeat_path)
        try:
            response = await redis.xreadgroup(
                settings.consumer_group,
                settings.consumer_name,
                {JOB_STREAM: ">"},
                count=1,
                block=settings.block_ms,
            )
        except ResponseError as error:
            # Stream 或 group 消失（例如 Redis 重啟且未持久化）：重建後繼續，不讓 worker 崩潰
            if "NOGROUP" not in str(error):
                raise
            logger.warning("job Stream 或 consumer group 不存在，重新建立")
            await ensure_consumer_group(redis, settings)
            continue
        for entry_id, fields in _flatten_entries(response):
            await _handle_entry(redis, settings, renderer, entry_id, fields)


# ─────────────────────────────────────────────────────────────────────────────


async def _handle_entry(
    redis: Redis, settings: WorkerSettings, renderer: ToonRenderer, entry_id: str, fields: dict[str, str]
) -> None:
    """解析並處理單筆 job；格式錯誤的訊息移到 dead letter，不重試。"""
    try:
        job = JobMessageV2.model_validate_json(fields[PAYLOAD_FIELD])
    except (KeyError, ValidationError) as error:
        logger.warning("無法解析 job 訊息，已移至 dead letter：entry_id=%s error=%s", entry_id, type(error).__name__)
        await redis.xadd(DEAD_LETTER_STREAM, {"source_entry_id": entry_id, "error": type(error).__name__, **fields})
        await redis.xack(JOB_STREAM, settings.consumer_group, entry_id)
        return

    await _report_started(redis, job.job_id)
    # 轉換是 CPU／磁碟密集的同步工作，丟到 thread 執行，避免卡住 event loop 與 heartbeat
    result = await _await_with_heartbeat(asyncio.to_thread(process_job, job, settings.uploads_dir, renderer), settings)
    await redis.xadd(RESULT_STREAM, {PAYLOAD_FIELD: result.model_dump_json()})
    await redis.xack(JOB_STREAM, settings.consumer_group, entry_id)


async def _report_started(redis: Redis, job_id: int) -> None:
    """回報開始處理；失敗只記錄並照常轉換，Job 此時仍受排隊逾時保護，不必因此中斷。"""
    try:
        await redis.xadd(
            RESULT_STREAM, {PAYLOAD_FIELD: ResultMessageV1(job_id=job_id, status="started").model_dump_json()}
        )
    except RedisError as error:
        logger.warning("回報開始處理失敗：job_id=%s error=%s", job_id, type(error).__name__)


async def _await_with_heartbeat[T](work: Coroutine[Any, Any, T], settings: WorkerSettings) -> T:
    """等待轉換完成，期間定期更新 heartbeat；伺服器上單張可能要 15 分鐘，不能被 healthcheck 判定為卡住。

    轉換本身卡死時 heartbeat 仍會更新，這種情況交給 API 端的 Job 逾時處理。
    """
    task = asyncio.ensure_future(work)
    while True:
        done, _ = await asyncio.wait({task}, timeout=settings.block_ms / 1000)
        if done:
            return task.result()
        _touch_heartbeat(settings.heartbeat_path)


def _flatten_entries(response: XReadGroupResponse) -> list[tuple[str, dict[str, str]]]:
    """把 XREADGROUP 回傳攤平成 (entry_id, fields)；連線固定 RESP2，回傳必為 list 結構。"""
    if not isinstance(response, list):
        raise TypeError(f"預期 RESP2 的 list 回傳格式，實際為 {type(response).__name__}")
    return [(entry_id, fields) for _stream, entries in response for entry_id, fields in entries]


def _touch_heartbeat(path: Path) -> None:
    """更新 heartbeat 檔案時間，供 Docker healthcheck 判斷主迴圈仍在運作。"""
    path.touch()
