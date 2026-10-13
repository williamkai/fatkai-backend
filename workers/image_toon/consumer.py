import asyncio
import logging
import os
from collections.abc import Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any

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
    STREAM_MAXLEN,
    JobMessageV2,
    ResultMessageV1,
)
from workers.image_toon.pipeline import process_job

# 只在型別檢查時引入，讓本模組不必載入 torch／diffusers（也讓單元測試不需要 image-toon 依賴）
if TYPE_CHECKING:
    from workers.image_toon.renderer import ToonRenderer

logger = logging.getLogger(__name__)

# 卡死的同步推論無法被中斷，只能結束整個進程；非零 exit code 讓 Docker restart policy 重啟（M-015）
_HUNG_JOB_EXIT_CODE = 70
# 結果 XADD 失敗時的重送次數與間隔（秒 × 第幾次）
_RESULT_PUBLISH_ATTEMPTS = 3
_RESULT_PUBLISH_RETRY_SECONDS = 1.0


class JobTimeoutError(Exception):
    """單筆 Job 超過 job_timeout_seconds 仍未結束；背景 thread 可能卡在原生推論，已無法回收。"""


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
        await redis.xadd(
            DEAD_LETTER_STREAM,
            {"source_entry_id": entry_id, "error": type(error).__name__, **fields},
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
        await redis.xack(JOB_STREAM, settings.consumer_group, entry_id)
        return

    await _report_started(redis, job.job_id)
    # 轉換是 CPU／磁碟密集的同步工作，丟到 thread 執行，避免卡住 event loop 與 heartbeat
    try:
        result = await _await_with_heartbeat(
            asyncio.to_thread(process_job, job, settings.uploads_dir, renderer, settings.max_source_pixels), settings
        )
    except JobTimeoutError:
        await _fail_hung_job_and_terminate(redis, settings, job.job_id, entry_id)
        return
    await _publish_result(redis, settings, result)
    await redis.xack(JOB_STREAM, settings.consumer_group, entry_id)


async def _publish_result(redis: Redis, settings: WorkerSettings, result: ResultMessageV1) -> None:
    """把結果送進 Result Stream；短暫失敗重送，仍失敗就刪除已寫出的輸出檔再往外拋（M-013）。

    結果送不出去時 API 永遠不會登記這個檔案，留在 uploads 只是無人認領的殘留；Job 之後由 API 端逾時標記 failed。
    """
    for attempt in range(1, _RESULT_PUBLISH_ATTEMPTS + 1):
        try:
            await redis.xadd(
                RESULT_STREAM, {PAYLOAD_FIELD: result.model_dump_json()}, maxlen=STREAM_MAXLEN, approximate=True
            )
            return
        except RedisError as error:
            logger.warning("回報結果失敗（第 %s 次）：job_id=%s error=%s", attempt, result.job_id, type(error).__name__)
            if attempt == _RESULT_PUBLISH_ATTEMPTS:
                _remove_unpublished_output(settings.uploads_dir, result)
                raise
            await asyncio.sleep(_RESULT_PUBLISH_RETRY_SECONDS * attempt)


def _remove_unpublished_output(uploads_dir: Path, result: ResultMessageV1) -> None:
    """刪除結果沒送出去的輸出檔；檔名是 worker 自己產生的單一檔名，仍檢查不含路徑以防意外。"""
    name = result.output_filename
    if name is None or Path(name).name != name:
        return
    (uploads_dir / name).unlink(missing_ok=True)
    logger.warning("結果無法回報，已刪除未登記的輸出檔：job_id=%s", result.job_id)


async def _report_started(redis: Redis, job_id: int) -> None:
    """回報開始處理；失敗只記錄並照常轉換，Job 此時仍受排隊逾時保護，不必因此中斷。"""
    try:
        await redis.xadd(
            RESULT_STREAM,
            {PAYLOAD_FIELD: ResultMessageV1(job_id=job_id, status="started").model_dump_json()},
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
    except RedisError as error:
        logger.warning("回報開始處理失敗：job_id=%s error=%s", job_id, type(error).__name__)


async def _await_with_heartbeat[T](work: Coroutine[Any, Any, T], settings: WorkerSettings) -> T:
    """等待轉換完成，期間定期更新 heartbeat；伺服器上單張可能要 15 分鐘，不能被 healthcheck 判定為卡住。

    超過 job_timeout_seconds 仍未完成就拋 JobTimeoutError：asyncio 取消不了已在 thread 內執行的同步推論，
    卡死時 heartbeat 仍會更新，所以必須靠這個期限偵測，再由呼叫端結束進程（M-015）。
    """
    task = asyncio.ensure_future(work)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.job_timeout_seconds
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise JobTimeoutError
        done, _ = await asyncio.wait({task}, timeout=min(settings.block_ms / 1000, remaining))
        if done:
            return task.result()
        _touch_heartbeat(settings.heartbeat_path)


async def _fail_hung_job_and_terminate(redis: Redis, settings: WorkerSettings, job_id: int, entry_id: str) -> None:
    """Job 超時：盡力回報 failed 並 ACK（避免重啟後同一筆再卡死），然後結束整個 worker 進程。

    通知失敗不能擋住終止；Job 仍受 API 端處理逾時保護。"""
    logger.error(
        "job 超過執行期限（%s 秒），worker 即將結束並由容器重啟：job_id=%s", settings.job_timeout_seconds, job_id
    )
    result = ResultMessageV1(job_id=job_id, status="failed", error="轉換逾時，Worker 已重啟，請稍後再試")
    try:
        await redis.xadd(
            RESULT_STREAM, {PAYLOAD_FIELD: result.model_dump_json()}, maxlen=STREAM_MAXLEN, approximate=True
        )
        await redis.xack(JOB_STREAM, settings.consumer_group, entry_id)
    except RedisError as error:
        logger.warning("回報逾時結果失敗：job_id=%s error=%s", job_id, type(error).__name__)
    _terminate_process()


def _terminate_process() -> None:
    """立即結束進程；不能用一般 sys.exit／asyncio.run 收尾，因為它們會等待卡死的 thread。"""
    logging.shutdown()
    os._exit(_HUNG_JOB_EXIT_CODE)


def _flatten_entries(response: XReadGroupResponse) -> list[tuple[str, dict[str, str]]]:
    """把 XREADGROUP 回傳攤平成 (entry_id, fields)；連線固定 RESP2，回傳必為 list 結構。"""
    if not isinstance(response, list):
        raise TypeError(f"預期 RESP2 的 list 回傳格式，實際為 {type(response).__name__}")
    return [(entry_id, fields) for _stream, entries in response for entry_id, fields in entries]


def _touch_heartbeat(path: Path) -> None:
    """更新 heartbeat 檔案時間，供 Docker healthcheck 判斷主迴圈仍在運作。"""
    path.touch()
