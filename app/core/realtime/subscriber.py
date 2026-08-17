import asyncio
import contextlib
import json
from typing import Any

from loguru import logger
from redis.asyncio import Redis

from app.core.realtime._constants import FORCE_DISCONNECT_EVENT
from app.core.realtime.connection_manager import ConnectionManager

_RECONNECT_DELAY_SECONDS = 3.0
_ALERT_AFTER_CONSECUTIVE_FAILURES = 3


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
        self._consecutive_failures = 0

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
        """監聽迴圈的 supervisor：意外斷線（如 Redis pub/sub 連線中斷）時記錄警告、
        稍作等待後重新 psubscribe，避免單次斷線就讓整個 worker process 永久失去
        realtime 推播能力。CancelledError 是正常關閉流程的訊號，直接往外拋出，
        讓 stop() 能完成收尾，不會被此重連機制吞掉。

        部署換版時舊容器網路被拆掉會觸發一次性的斷線，屬預期內且會自動復原；未達
        _ALERT_AFTER_CONSECUTIVE_FAILURES 前只留本機 log，避免每次發版都送一則無害
        的 Sentry 新 issue，連續失敗到門檻才真正告警。"""
        while True:
            try:
                await self._listen_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                self._consecutive_failures += 1
                if self._consecutive_failures >= _ALERT_AFTER_CONSECUTIVE_FAILURES:
                    logger.exception("Realtime pub/sub 監聽持續中斷，將於稍後重新連線")
                else:
                    logger.warning(
                        "Realtime pub/sub 監聽意外中斷，將於稍後重新連線（第 {} 次，未達告警門檻）",
                        self._consecutive_failures,
                    )
                await asyncio.sleep(_RECONNECT_DELAY_SECONDS)

    async def _listen_once(self) -> None:
        pubsub = self._redis.pubsub()
        try:
            await pubsub.psubscribe(self._pattern)
            self._consecutive_failures = 0
            async for message in pubsub.listen():
                if message["type"] != "pmessage":
                    continue
                await self._dispatch(message["channel"], message["data"])
        finally:
            await pubsub.punsubscribe(self._pattern)
            await pubsub.aclose()

    async def _dispatch(self, channel: str, raw: str) -> None:
        envelope = self._try_parse(raw)
        if envelope is not None and envelope.get("event") == FORCE_DISCONNECT_EVENT:
            data = envelope["data"]
            user_id = data.get("user_id")
            if user_id is None:
                await self._connection_manager.disconnect_room(channel, code=data["code"])
            else:
                await self._connection_manager.disconnect_user(channel, user_id, code=data["code"])
            return
        await self._connection_manager.broadcast_local(channel, raw)

    @staticmethod
    def _try_parse(raw: str) -> dict[str, Any] | None:
        try:
            return json.loads(raw)
        except json.JSONDecodeError, TypeError:
            return None
