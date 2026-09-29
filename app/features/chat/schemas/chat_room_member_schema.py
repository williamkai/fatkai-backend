from datetime import datetime

from pydantic import Field

from app.features.chat.constants import CHAT_DISPLAY_NAME_MAX_LENGTH
from app.shared.base_schema import AutoSchema


class ChatRoomMemberDisplayNameUpdate(AutoSchema):
    """[更新請求] 設定／變更自己在房間內的顯示名稱；房間內需唯一，設定前不可發言"""

    display_name: str = Field(..., min_length=1, max_length=CHAT_DISPLAY_NAME_MAX_LENGTH, description="房間內顯示名稱")


class ChatRoomMemberListChanged(AutoSchema):
    """[WS 推播] 成員名單有變動（加入／被移出／被解除封鎖），不帶名單內容，前端收到後應重新呼叫成員清單 API"""


class ChatRoomMemberListParams(AutoSchema):
    """[查詢參數封裝] 成員清單分頁"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁成員數 (最大 100)")


class ChatRoomMemberRead(AutoSchema):
    """[列表回應] 聊天室成員；房主呼叫時包含已封鎖成員，一般成員只看得到未封鎖成員"""

    user_id: int = Field(..., description="使用者 ID")
    display_name: str | None = Field(None, description="房間內顯示名稱；尚未設定則為 null")
    is_owner: bool = Field(..., description="是否為房主")
    is_banned: bool = Field(..., description="是否已被移出（封鎖）；僅房主／管理員看得到 true 的項目")
    joined_at: datetime = Field(..., description="加入時間")
