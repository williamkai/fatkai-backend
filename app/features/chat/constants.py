"""Chat feature 的長度上限、即時推播頻道命名與事件類型常數。"""

from enum import StrEnum

CHAT_ROOM_NAME_MAX_LENGTH = 100
CHAT_ROOM_PASSWORD_MAX_LENGTH = 100
CHAT_DISPLAY_NAME_MAX_LENGTH = 50
CHAT_MESSAGE_CONTENT_MAX_LENGTH = 1000


class ChatEventType(StrEnum):
    """聊天室 WS 事件類型。

    MESSAGE_CREATED、MEMBER_LIST_CHANGED、ONLINE_COUNT_CHANGED 皆透過 Redis Pub/Sub
    廣播給房間內所有連線；ERROR 只回給觸發錯誤的單一連線（例如發言頻率超限、尚未設定暱稱），不經過 Redis。
    踢人／房間刪除的強制斷線走 app/core/realtime 的獨立保留事件，不使用這裡的列舉。
    """

    MESSAGE_CREATED = "message_created"
    MEMBER_LIST_CHANGED = "member_list_changed"
    """成員名單有變動（加入／被移出／被解除封鎖）；前端收到後應重新呼叫成員清單 API，本事件不帶名單內容。"""
    ONLINE_COUNT_CHANGED = "online_count_changed"
    """即時在線人數變動（有連線建立／中斷）；data 直接帶最新人數，前端不需額外呼叫 API。"""
    ERROR = "error"


CHAT_ROOM_CHANNEL_PATTERN = "chat:*:events"
"""worker 啟動時 psubscribe 用的 pattern；涵蓋所有聊天室，避免逐房間動態訂閱/取消訂閱。"""


CHAT_WS_CLOSE_BANNED = 4001
"""自訂 WS close code（4000-4999 為私有保留區間）：使用者已被移出聊天室，前端需與密碼錯誤區分顯示。"""

CHAT_WS_CLOSE_PASSWORD_INCORRECT = 4002
"""自訂 WS close code：非公開聊天室密碼未帶或錯誤。"""


def chat_room_channel(room_id: int) -> str:
    """單一聊天室即時推播的 Redis 頻道名稱；WS room key 與實際 publish 的頻道皆比照此格式。"""
    return f"chat:{room_id}:events"


def chat_room_online_key(room_id: int) -> str:
    """聊天室目前在線人數計數器的 Redis key（INCR/DECR，非持久資料）。"""
    return f"chat_room_online:{room_id}"
