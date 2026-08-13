from pydantic import Field

from app.features.chat.constants import CHAT_DISPLAY_NAME_MAX_LENGTH
from app.shared.base_schema import AutoSchema


class ChatRoomMemberDisplayNameUpdate(AutoSchema):
    """[更新請求] 設定／變更自己在房間內的顯示名稱；房間內需唯一，設定前不可發言"""

    display_name: str = Field(..., min_length=1, max_length=CHAT_DISPLAY_NAME_MAX_LENGTH, description="房間內顯示名稱")
