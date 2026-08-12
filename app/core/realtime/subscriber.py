import asyncio
import contextlib

from loguru import logger
from redis.asyncio import Redis

from app.core.realtime.connection_manager import ConnectionManager


class RealtimeSubscriber:
    """啟動時對指定 pattern 做 psubscribe；收到訊息後轉發給本 worker 的 ConnectionManager。

    每個 worker process 各自持有一份，彼此透過 Redis Pub/Sub 傳遞訊息，
    解決純記憶體 connection manager 無法跨 process 推播的問題。
    """

    def __init__(self, redis: Redis, connection_manager: ConnectionManager, pattern: str) -> None:
        self._redis = redis
        self._connection_manager = connection_manager
        self._pattern = pattern
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _listen(self) -> None:
        pubsub = self._redis.pubsub()
        await pubsub.psubscribe(self._pattern)
        try:
            async for message in pubsub.listen():
                if message["type"] != "pmessage":
                    continue
                await self._connection_manager.broadcast_local(message["channel"], message["data"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Realtime pub/sub 監聽發生未預期錯誤")
            raise
        finally:
            await pubsub.punsubscribe(self._pattern)
            await pubsub.aclose()
