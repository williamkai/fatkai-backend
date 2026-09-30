import asyncio
import contextlib
import os
import socket
import time

from loguru import logger
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from redis.typing import XReadGroupResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.postgres import AsyncSessionLocal
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.image_transform.constants import PAYLOAD_FIELD, RESULT_CONSUMER_GROUP, RESULT_STREAM
from app.features.image_transform.repositories import ImageTransformJobRepository, ImageTransformStyleRepository
from app.features.image_transform.schemas.job_message_schema import ImageTransformResultMessage
from app.features.image_transform.services import ImageTransformService

# XREADGROUP 最長阻塞時間；專用連線的 socket timeout 需大於此值
_BLOCK_MS = 5_000
_SOCKET_TIMEOUT_SECONDS = 15.0
_READ_COUNT = 10
_RETRY_DELAY_SECONDS = 5.0
# 逾時掃描間隔；多個 uvicorn worker 各自執行，批次 UPDATE 本身冪等
_SWEEP_INTERVAL_SECONDS = 60.0
# 殘留輸出檔掃描間隔（M-013）；要掃 uploads 目錄，不需要像逾時掃描那麼頻繁
_PURGE_INTERVAL_SECONDS = 3600.0


class ImageTransformResultConsumer:
    """API 端背景迴圈：從 worker 結果 Stream 取回結果並回寫 Job，順便定期標記逾時 Job。

    每個 uvicorn worker process 各持有一份，以同一個 consumer group 分攤訊息，同一筆結果只會被一個
    process 處理。與 RealtimeSubscriber 相同，由 lifespan 啟動與停止。

    使用專用 Redis 連線：共用連線池的 socket timeout 很短，無法承受 XREADGROUP 的阻塞等待。
    """

    def __init__(self) -> None:
        self._redis = Redis.from_url(
            settings.DATABASE.redis.url,
            decode_responses=True,
            protocol=2,
            socket_timeout=_SOCKET_TIMEOUT_SECONDS,
            socket_connect_timeout=settings.DATABASE.redis.socket_connect_timeout_seconds,
        )
        self._consumer_name = f"{socket.gethostname()}-{os.getpid()}"
        self._task: asyncio.Task[None] | None = None
        # monotonic 起點為開機時間，初始值用 -inf 才能確保第一次必定到期
        self._last_sweep = float("-inf")
        self._last_purge = float("-inf")

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self._remove_consumer()
        await self._redis.aclose()

    async def _remove_consumer(self) -> None:
        """從 group 移除本 process 的 consumer；名稱含 PID，不移除會隨每次重啟／部署累積。

        每筆結果處理完就 XACK，本 consumer 不會留有 pending 訊息，移除不會遺失結果。
        """
        try:
            await self._redis.xgroup_delconsumer(RESULT_STREAM, RESULT_CONSUMER_GROUP, self._consumer_name)
        except RedisError as error:
            logger.bind(exception_type=type(error).__name__).warning("移除圖片轉換結果 consumer 失敗")

    async def _run(self) -> None:
        """supervisor：Redis 或資料庫短暫異常時記錄後稍候重試，不讓背景迴圈永久停止。"""
        while True:
            try:
                await self._ensure_group()
                while True:
                    await self._consume_once()
                    await self._sweep_if_due()
                    await self._purge_unregistered_if_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("圖片轉換結果 consumer 發生錯誤，稍後重試")
                await asyncio.sleep(_RETRY_DELAY_SECONDS)

    async def _ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(RESULT_STREAM, RESULT_CONSUMER_GROUP, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def _consume_once(self) -> None:
        response = await self._redis.xreadgroup(
            RESULT_CONSUMER_GROUP,
            self._consumer_name,
            {RESULT_STREAM: ">"},
            count=_READ_COUNT,
            block=_BLOCK_MS,
        )
        for entry_id, fields in _flatten_entries(response):
            await self._handle_entry(fields)
            await self._redis.xack(RESULT_STREAM, RESULT_CONSUMER_GROUP, entry_id)

    async def _handle_entry(self, fields: dict[str, str]) -> None:
        """處理單筆結果。格式錯誤或回寫失敗都記錄後確認，不重試；對應 Job 會由逾時掃描標記為 failed。"""
        try:
            message = ImageTransformResultMessage.model_validate_json(fields[PAYLOAD_FIELD])
        except (KeyError, ValidationError) as error:
            logger.bind(exception_type=type(error).__name__).warning("無法解析圖片轉換結果訊息，已略過")
            return
        try:
            async with AsyncSessionLocal() as session:
                await _build_service(session, self._redis).apply_result(message)
        except Exception:
            logger.bind(job_id=message.job_id).exception("圖片轉換結果回寫失敗，Job 將由逾時掃描標記為 failed")

    async def _sweep_if_due(self) -> None:
        now = time.monotonic()
        if now - self._last_sweep < _SWEEP_INTERVAL_SECONDS:
            return
        self._last_sweep = now
        async with AsyncSessionLocal() as session:
            count = await _build_service(session, self._redis).fail_stale_jobs()
        if count:
            logger.bind(count=count).warning("已將逾時的圖片轉換 Job 標記為 failed")

    async def _purge_unregistered_if_due(self) -> None:
        """定期清除沒有 FileResource 指向的殘留輸出檔；失敗只記錄，不影響結果回寫迴圈。"""
        now = time.monotonic()
        if now - self._last_purge < _PURGE_INTERVAL_SECONDS:
            return
        self._last_purge = now
        try:
            async with AsyncSessionLocal() as session:
                count = await _build_service(session, self._redis).purge_unregistered_outputs()
        except Exception:
            logger.exception("清除殘留圖片轉換輸出檔失敗，稍後重試")
            return
        if count:
            logger.bind(count=count).warning("已清除沒有記錄指向的殘留圖片轉換輸出檔")


# ─────────────────────────────────────────────────────────────────────────────


def _build_service(session: AsyncSession, redis: Redis) -> ImageTransformService:
    """背景迴圈沒有 FastAPI DI，依 provider 相同的組裝方式手動建立 service。"""
    file_service = FileService(session=session, file_resource_repo=FileResourceRepository(session))
    return ImageTransformService(
        session=session,
        job_repo=ImageTransformJobRepository(session),
        style_repo=ImageTransformStyleRepository(session),
        file_service=file_service,
        redis=redis,
    )


def _flatten_entries(response: XReadGroupResponse) -> list[tuple[str, dict[str, str]]]:
    """把 XREADGROUP 回傳攤平成 (entry_id, fields)；連線固定 RESP2，回傳必為 list 結構。"""
    if not isinstance(response, list):
        raise TypeError(f"預期 RESP2 的 list 回傳格式，實際為 {type(response).__name__}")
    return [(entry_id, fields) for _stream, entries in response for entry_id, fields in entries]
