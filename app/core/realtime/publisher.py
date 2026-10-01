import json

from loguru import logger
from redis.asyncio import Redis

from app.core.realtime._constants import FORCE_DISCONNECT_EVENT
from app.shared.base_schema import AutoSchema


async def publish_event(redis: Redis, channel: str, event: str, data: AutoSchema) -> None:
    """把 {event, data} 信封序列化後發布到指定 Redis 頻道；本地 fan-out 由 RealtimeSubscriber 負責。

    呼叫端是一般 REST endpoint 背後的 Service／Use Case（例如 CommentUseCase.create_comment），
    不是 WebSocket endpoint 本身——留言是走 HTTP POST 寫進資料庫，寫完之後才呼叫這裡「順便」
    通知所有正開著 WebSocket 的前端。這裡只是「發布」，redis.publish() 呼叫完就結束，
    不會等、也不知道有沒有人在聽；真正收到並轉發給前端連線的是另一支 process 裡的
    RealtimeSubscriber（見 subscriber.py），兩者透過 Redis Pub/Sub 這個頻道解耦。

    channel 命名慣例：note_comments_channel(note_id) / chat_room_channel(room_id)，
    對應 WS endpoint 用同一個函式算出的 room key——兩邊算出同一個字串，才能對到同一個房間。

    這一步永遠發生在呼叫端自己的資料庫寫入已經 commit 成功之後（DB 才是真相來源），廣播本身
    是盡力而為（best-effort）：Redis 短暫不可用時只記錄警告、不往外拋，避免讓已經成功的業務
    寫入被一個純通知性質的失敗連累（例如讓整條 WebSocket 連線或呼叫端的 HTTP 請求跟著失敗）。
    """
    payload = {"event": event, "data": data.model_dump(mode="json")}
    try:
        await redis.publish(channel, json.dumps(payload))
    except Exception as error:
        logger.bind(channel=channel, event=event, exception_type=type(error).__name__).warning(
            "Redis publish_event 失敗，本次即時廣播已跳過"
        )


async def publish_force_disconnect(redis: Redis, channel: str, *, user_id: int | None = None, code: int) -> None:
    """發布跨 worker 的強制斷線指令；RealtimeSubscriber 收到後呼叫 ConnectionManager 對應方法，
    不會被當成一般訊息廣播給前端連線。user_id 為 None 代表斷開整個 room（例如房間被刪除），
    指定 user_id 則只斷開該使用者的連線（例如踢人）。

    跟 publish_event() 走同一個 Redis 頻道，但事件名稱固定用 FORCE_DISCONNECT_EVENT 這個保留字，
    RealtimeSubscriber._dispatch() 靠這個名稱把它跟一般留言/訊息事件分流，不會誤送到前端。
    chat（踢人、刪房）與 note（筆記轉私人、下架、刪除時關閉匿名留言 room）會用到。

    同樣是盡力而為：Redis 失敗只記錄警告，不往外拋（理由同 publish_event）。"""
    payload = {"event": FORCE_DISCONNECT_EVENT, "data": {"user_id": user_id, "code": code}}
    try:
        await redis.publish(channel, json.dumps(payload))
    except Exception as error:
        logger.bind(channel=channel, exception_type=type(error).__name__).warning(
            "Redis publish_force_disconnect 失敗，本次強制斷線指令已跳過"
        )
