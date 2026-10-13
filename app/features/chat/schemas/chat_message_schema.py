from datetime import datetime

from pydantic import Field

from app.features.chat.constants import (
    CHAT_CLIENT_ID_MAX_LENGTH,
    CHAT_CLIENT_ID_PATTERN,
    CHAT_MESSAGE_CONTENT_MAX_LENGTH,
)
from app.shared.base_schema import AutoSchema


class ChatMessageCreate(AutoSchema):
    """[WS 輸入] 使用者透過 WebSocket 送出的訊息內容"""

    content: str = Field(..., min_length=1, max_length=CHAT_MESSAGE_CONTENT_MAX_LENGTH, description="訊息內容")
    client_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=CHAT_CLIENT_ID_MAX_LENGTH,
        pattern=CHAT_CLIENT_ID_PATTERN,
        description="用戶端產生的送出識別碼（選填，建議 UUID）；帶了才會收到 message_ack，失敗事件也會帶回同值",
    )


class ChatMessageUpdate(AutoSchema):
    """[更新請求] 修改訊息內容（僅本人，且須在 CHAT_MESSAGE_EDIT_WINDOW_MINUTES 內）"""

    content: str = Field(..., min_length=1, max_length=CHAT_MESSAGE_CONTENT_MAX_LENGTH, description="訊息內容")


class ChatMessageRead(AutoSchema):
    """[回應/推播] 單則訊息；REST 歷史訊息列表與 WS message_created／message_updated 事件共用同一形狀"""

    id: int = Field(..., description="訊息 ID")
    room_id: int = Field(..., description="所屬房間 ID")
    user_id: int = Field(..., description="發送者 ID")
    display_name: str | None = Field(None, description="發送者目前在此房間的顯示名稱（改名後，歷史訊息也會顯示新名稱）")
    is_deleted: bool = Field(..., description="是否已刪除；已刪除時 content 為 null")
    content: str | None = Field(None, description="訊息內容；已刪除則為 null")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間；等於 created_at 代表尚未被編輯過")


class ChatMessagePatch(AutoSchema):
    """[即時推播] message_deleted 事件的局部異動內容；前端已持有完整項目，只需覆寫這幾個欄位
    （刪除時 content 為 null，語意比照 ChatMessageRead）。"""

    id: int = Field(..., description="訊息 ID")
    room_id: int = Field(..., description="所屬房間 ID")
    content: str | None = Field(None, description="訊息內容；已刪除則為 null")
    is_deleted: bool = Field(..., description="是否已刪除")
    updated_at: datetime = Field(..., description="最後更新時間")


class ChatMessageListParams(AutoSchema):
    """[查詢參數封裝] 訊息歷史 cursor 分頁；往上捲動載入更舊訊息"""

    before_id: int | None = Field(default=None, description="回傳此 id 之前的訊息；留空代表載入最新一批")
    limit: int = Field(default=100, ge=1, le=100, description="單次載入筆數上限 (最大 100)")
