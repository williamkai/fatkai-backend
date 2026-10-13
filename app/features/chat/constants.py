"""Chat feature 的長度上限、即時推播頻道命名與事件類型常數。"""

from enum import StrEnum

CHAT_ROOM_NAME_MAX_LENGTH = 100
CHAT_ROOM_PASSWORD_MIN_LENGTH = 8
CHAT_DISPLAY_NAME_MAX_LENGTH = 50
CHAT_MESSAGE_CONTENT_MAX_LENGTH = 1000
CHAT_CLIENT_ID_MAX_LENGTH = 36
CHAT_CLIENT_ID_PATTERN = r"^[A-Za-z0-9_-]+$"

CHAT_WS_SESSION_RECHECK_SECONDS = 60.0
"""WS 連線閒置時重驗 Token 撤銷（登出／權限變更）的間隔；不必等到下次發言才生效（Q-014）。"""

CHAT_MESSAGE_EDIT_WINDOW_MINUTES = 60
"""訊息可編輯的時間窗（從 created_at 起算）；僅限制編輯，刪除不受此限。"""

CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS = 24 * 60 * 60
"""在線名單 Hash 的滑動 TTL（見 known-design-decisions.md）：每次 _mark_online／_mark_offline
寫入時一併續命，讓完全沒有連線異動的房間 Hash 最終自然過期，避免 worker 異常中止時的殘值永久留存。"""


class ChatEventType(StrEnum):
    """聊天室 WS 事件類型。

    MESSAGE_CREATED、MESSAGE_UPDATED、MESSAGE_DELETED、MEMBER_LIST_CHANGED、ONLINE_COUNT_CHANGED
    皆透過 Redis Pub/Sub 廣播給房間內所有連線；JOINED、ERROR 只回給觸發的單一連線，不經過 Redis。
    踢人／房間刪除的強制斷線走 app/core/realtime 的獨立保留事件，不使用這裡的列舉。
    """

    JOINED = "joined"
    """連線建立完成、authorize_and_join 已 commit（成員資格已確實存在）後才送出；websocket.accept()
    會讓瀏覽器端 onopen 立刻觸發，但 accept() 之後才做的業務驗證（含第一次加入時的 member INSERT）
    是非同步的，onopen 當下不保證已經跑完。前端必須等到收到這個事件，才可以打歷史訊息／成員清單
    這類要求「成員資格已存在」的 REST API，否則第一次加入時可能在 member 列還沒 commit 前就送出
    REST 請求，收到 AUTH_ACCESS_DENIED。"""
    MESSAGE_CREATED = "message_created"
    MESSAGE_UPDATED = "message_updated"
    """訊息內容被編輯（僅本人、且須在 CHAT_MESSAGE_EDIT_WINDOW_MINUTES 內）；data 為完整 ChatMessageRead。"""
    MESSAGE_DELETED = "message_deleted"
    """訊息被刪除（本人或房主／admin 代刪，不限時間）；data 為 ChatMessagePatch，content 固定為 null。"""
    MEMBER_LIST_CHANGED = "member_list_changed"
    """成員名單有變動（加入／被移出／被解除封鎖）；前端收到後應重新呼叫成員清單 API，本事件不帶名單內容。"""
    ONLINE_COUNT_CHANGED = "online_count_changed"
    """即時在線人數變動（有連線建立／中斷）；data 直接帶最新人數，前端不需額外呼叫 API。"""
    ERROR = "error"
    """只回給觸發的單一連線；data.message 為說明，若該次送出帶有 client_id 則一併帶回，前端據此還原對應的草稿。"""
    MESSAGE_ACK = "message_ack"
    """訊息已成功寫入後只回給送出者的確認；data.client_id 為該次送出帶來的識別碼（未帶 client_id 則不送）。
    與 message_created 廣播互不依賴，前端以 client_id 配對「已送出、尚未確認」的暫存內容。"""


CHAT_ROOM_CHANNEL_PATTERN = "chat:*:events"
"""worker 啟動時 psubscribe 用的 pattern；涵蓋所有聊天室，避免逐房間動態訂閱/取消訂閱。"""


CHAT_WS_CLOSE_BANNED = 4001
"""自訂 WS close code（4000-4999 為私有保留區間）：使用者已被移出聊天室，前端需與密碼錯誤區分顯示。"""

CHAT_WS_CLOSE_PASSWORD_INCORRECT = 4002
"""自訂 WS close code：非公開聊天室密碼未帶或錯誤。"""

CHAT_WS_CLOSE_PASSWORD_LOCKED = 4003
"""自訂 WS close code：同一使用者對同一非公開聊天室密碼錯誤次數過多，暫時鎖定；前端需與一般密碼錯誤區分顯示。"""

CHAT_PASSWORD_MAX_FAILURES = 5
"""同一 (房間, 使用者) 在鎖定視窗內允許的密碼錯誤次數；達到後直接拒絕，不再執行 bcrypt 驗證（S17）。"""

CHAT_PASSWORD_LOCK_SECONDS = 15 * 60
"""失敗計數 key 的 TTL，也是達門檻後的鎖定時間：每次錯誤都重設，最後一次錯誤起算 15 分鐘後自動解除。"""


def chat_room_channel(room_id: int) -> str:
    """單一聊天室即時推播的 Redis 頻道名稱；WS room key 與實際 publish 的頻道皆比照此格式。"""
    return f"chat:{room_id}:events"


def chat_room_online_members_key(room_id: int) -> str:
    """聊天室目前在線成員的 Redis key（Hash：field=user_id、value=該使用者目前開著的連線數，非持久資料）。
    用連線數而非單純存在與否，是為了讓同一人開多個分頁時，關掉其中一個分頁不會被誤判為離線。
    遞減到 <=0 時刻意不刪除 field（避免刪除與並行重新連線之間的競態），因此不可用 HLEN／HKEYS
    判斷在線；一律要用 HGETALL 取回後過濾 value > 0 才是目前真正在線的使用者。"""
    return f"chat_room_online:{room_id}"


def chat_room_password_failures_key(room_id: int, user_id: int) -> str:
    """(房間, 使用者) 的密碼錯誤計數 key（字串計數，帶 TTL；密碼驗證成功時刪除）。"""
    return f"chat_room_pw_fail:{room_id}:{user_id}"
