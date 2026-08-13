import json

from redis.asyncio import Redis

from app.core.realtime._constants import FORCE_DISCONNECT_EVENT
from app.shared.base_schema import AutoSchema


async def publish_event(redis: Redis, channel: str, event: str, data: AutoSchema) -> None:
    """把 {event, data} 信封序列化後發布到指定 Redis 頻道；本地 fan-out 由 RealtimeSubscriber 負責。"""
    payload = {"event": event, "data": data.model_dump(mode="json")}
    await redis.publish(channel, json.dumps(payload))


async def publish_force_disconnect(redis: Redis, channel: str, *, user_id: int | None = None, code: int) -> None:
    """發布跨 worker 的強制斷線指令；RealtimeSubscriber 收到後呼叫 ConnectionManager 對應方法，
    不會被當成一般訊息廣播給前端連線。user_id 為 None 代表斷開整個 room（例如房間被刪除），
    指定 user_id 則只斷開該使用者的連線（例如踢人）。"""
    payload = {"event": FORCE_DISCONNECT_EVENT, "data": {"user_id": user_id, "code": code}}
    await redis.publish(channel, json.dumps(payload))
