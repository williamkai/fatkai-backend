from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.features.date_invite.schemas.guest_public_schema import TimeSlotRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import DateInviteGuestStatus


class GuestCreate(AutoSchema):
    """[建立請求] 新增受邀者，後端會產生其專屬 token"""

    guest_label: str | None = Field(None, max_length=100, description="自行備註是哪位朋友（訪客不可見）")


class GuestResponseRead(AutoSchema):
    """[回傳格式] 受邀者已提交的回覆內容，host 檢視名單／定案時參考用"""

    selected_location_id: int | None
    selected_time_slots: list[TimeSlotRead] | None
    message: str | None
    submitted_at: datetime | None


class GuestRead(AutoSchema):
    """[回傳格式] 受邀者資訊（含 token，host 自己複製連結用）"""

    id: int
    token: str
    guest_label: str | None
    status: DateInviteGuestStatus
    created_at: datetime
    response: GuestResponseRead | None = None
