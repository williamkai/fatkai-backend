from collections.abc import Sequence

from redis.asyncio import Redis

from app.core.realtime.connection_manager import ConnectionManager
from app.core.realtime.subscriber import RealtimeSubscriber
from app.features.chat.constants import CHAT_ROOM_CHANNEL_PATTERN, CHAT_WS_CLOSE_BANNED
from app.features.chat.realtime_guard import ChatRecipientGuard
from app.features.note.constants import NOTE_COMMENTS_CHANNEL_PATTERN


def start_realtime_subscribers(redis: Redis, connection_manager: ConnectionManager) -> list[RealtimeSubscriber]:
    """建立並啟動 note 留言與 chat 聊天室兩個 RealtimeSubscriber；回傳的清單交給
    stop_realtime_subscribers() 在關閉時對稱地停止。"""
    chat_guard = ChatRecipientGuard()
    subscribers = [
        RealtimeSubscriber(redis=redis, connection_manager=connection_manager, pattern=NOTE_COMMENTS_CHANNEL_PATTERN),
        # 聊天室投遞前重驗成員資格：Ban／刪房間的斷線通知遺失時仍不會繼續收訊（H-002）
        RealtimeSubscriber(
            redis=redis,
            connection_manager=connection_manager,
            pattern=CHAT_ROOM_CHANNEL_PATTERN,
            recipient_guard=chat_guard,
            revoked_close_code=CHAT_WS_CLOSE_BANNED,
        ),
    ]
    for subscriber in subscribers:
        subscriber.start()
    return subscribers


async def stop_realtime_subscribers(subscribers: Sequence[RealtimeSubscriber]) -> None:
    """app 關閉時呼叫：依序停止每個訂閱者的背景監聽任務。"""
    for subscriber in subscribers:
        await subscriber.stop()
