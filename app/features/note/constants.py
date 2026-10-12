"""Note feature的有界讀取與摘要常數。"""

from enum import StrEnum

NOTE_LIST_CONTENT_SCAN_MAX_CHARS = 16_384
NOTE_CONTENT_PREVIEW_MAX_CHARS = 80
NOTE_COVER_IMAGE_URL_MAX_CHARS = 2_048
NOTE_ATTACHMENT_MAX_ITEMS = 100

NOTE_CONTENT_MAX_LENGTH = 250_000
NOTE_TAG_MAX_ITEMS = 20
NOTE_TAG_MAX_LENGTH = 50

COMMENT_CONTENT_MAX_LENGTH = 1000
COMMENT_REPLIES_MAX_PER_THREAD = 200
"""單一頂層留言底下的回覆數上限（含已刪除）；公開留言列表免登入且一次載入整串回覆，必須有界。"""


class CommentEventType(StrEnum):
    """留言即時推播事件類型；透過 Redis Pub/Sub 傳遞，前端依此分辨要新增還是覆寫既有項目。

    這幾個字串值就是 WS 訊息 {"event": ..., "data": ...} 信封裡 event 欄位的實際內容，
    前端 useNoteComments.ts 的 CommentEventType 型別必須跟這裡的字串完全對齊，
    改這裡任何一個值都要記得同步改前端，因為沒有共用 schema 或型別檢查會擋下不一致。"""

    CREATED = "comment_created"
    UPDATED = "comment_updated"
    DELETED = "comment_deleted"


NOTE_COMMENTS_CHANNEL_PATTERN = "note:*:comments"
"""worker 啟動時 psubscribe 用的 pattern；涵蓋所有筆記，避免逐篇動態訂閱/取消訂閱。
見 app/core/setup/lifespan.py 建立 RealtimeSubscriber 時傳入這個常數。"""


def note_comments_channel(note_id: int) -> str:
    """單篇筆記留言即時推播的 Redis 頻道名稱；WS room key 與實際 publish 的頻道皆比照此格式。

    這個字串同時扮演兩個角色，兩邊算出同一個值才能對上同一批連線：
    1. note_comment_ws.py 呼叫 hub.connect(room, ...) 時的 room key。
    2. comment_service.py／comment_use_case.py 呼叫 publish_event(redis, channel, ...) 時的 channel。
    """
    return f"note:{note_id}:comments"
