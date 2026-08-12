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


class CommentEventType(StrEnum):
    """留言即時推播事件類型；透過 Redis Pub/Sub 傳遞，前端依此分辨要新增還是覆寫既有項目。"""

    CREATED = "comment_created"
    UPDATED = "comment_updated"
    DELETED = "comment_deleted"


NOTE_COMMENTS_CHANNEL_PATTERN = "note:*:comments"
"""worker 啟動時 psubscribe 用的 pattern；涵蓋所有筆記，避免逐篇動態訂閱/取消訂閱。"""


def note_comments_channel(note_id: int) -> str:
    """單篇筆記留言即時推播的 Redis 頻道名稱；WS room key 與實際 publish 的頻道皆比照此格式。"""
    return f"note:{note_id}:comments"
