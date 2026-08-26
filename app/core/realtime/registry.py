from collections.abc import Sequence

from redis.asyncio import Redis

from app.core.realtime.connection_manager import ConnectionManager
from app.core.realtime.subscriber import RealtimeSubscriber
from app.features.chat.constants import CHAT_ROOM_CHANNEL_PATTERN
from app.features.note.constants import NOTE_COMMENTS_CHANNEL_PATTERN

REALTIME_CHANNEL_PATTERNS: tuple[str, ...] = (
    NOTE_COMMENTS_CHANNEL_PATTERN,
    CHAT_ROOM_CHANNEL_PATTERN,
)
"""全部 realtime pub/sub 訂閱者要 psubscribe 的 pattern 清單；新增一個訂閱者只需要在這裡加一行，
lifespan.py 不用再變動。"""


def start_realtime_subscribers(redis: Redis, connection_manager: ConnectionManager) -> list[RealtimeSubscriber]:
    """依 REALTIME_CHANNEL_PATTERNS 逐一建立並啟動 RealtimeSubscriber；回傳的清單交給
    stop_realtime_subscribers() 在關閉時對稱地停止。"""
    subscribers = [
        RealtimeSubscriber(redis=redis, connection_manager=connection_manager, pattern=pattern)
        for pattern in REALTIME_CHANNEL_PATTERNS
    ]
    for subscriber in subscribers:
        subscriber.start()
    return subscribers


async def stop_realtime_subscribers(subscribers: Sequence[RealtimeSubscriber]) -> None:
    """app 關閉時呼叫：依序停止每個訂閱者的背景監聽任務。"""
    for subscriber in subscribers:
        await subscriber.stop()
