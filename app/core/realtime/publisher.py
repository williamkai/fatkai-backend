import json

from redis.asyncio import Redis

from app.shared.base_schema import AutoSchema


async def publish_event(redis: Redis, channel: str, event: str, data: AutoSchema) -> None:
    """把 {event, data} 信封序列化後發布到指定 Redis 頻道；本地 fan-out 由 RealtimeSubscriber 負責。"""
    payload = {"event": event, "data": data.model_dump(mode="json")}
    await redis.publish(channel, json.dumps(payload))
