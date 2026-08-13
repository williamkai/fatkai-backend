"""Chat feature 的長度上限、即時推播頻道命名與事件類型常數。"""

from enum import StrEnum

CHAT_ROOM_NAME_MAX_LENGTH = 100
CHAT_ROOM_PASSWORD_MAX_LENGTH = 100
CHAT_DISPLAY_NAME_MAX_LENGTH = 50
CHAT_MESSAGE_CONTENT_MAX_LENGTH = 1000


class ChatEventType(StrEnum):
    """聊天室 WS 事件類型。

    MESSAGE_CREATED 透過 Redis Pub/Sub 廣播給房間內所有連線；
    ERROR 只回給觸發錯誤的單一連線（例如發言頻率超限、尚未設定暱稱），不經過 Redis。
    踢人／房間刪除的強制斷線走 app/core/realtime 的獨立保留事件，不使用這裡的列舉。
    """

    MESSAGE_CREATED = "message_created"
    ERROR = "error"


CHAT_ROOM_CHANNEL_PATTERN = "chat:*:events"
"""worker 啟動時 psubscribe 用的 pattern；涵蓋所有聊天室，避免逐房間動態訂閱/取消訂閱。"""


def chat_room_channel(room_id: int) -> str:
    """單一聊天室即時推播的 Redis 頻道名稱；WS room key 與實際 publish 的頻道皆比照此格式。"""
    return f"chat:{room_id}:events"


def chat_room_online_key(room_id: int) -> str:
    """聊天室目前在線人數計數器的 Redis key（INCR/DECR，非持久資料）。"""
    return f"chat_room_online:{room_id}"
