from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.shared.base_schema import AutoSchema


class GuestCreate(AutoSchema):
    """[建立請求] 新增受邀者，後端會產生其專屬 token"""

    guest_label: str | None = Field(None, max_length=100, description="自行備註是哪位朋友（訪客不可見）")


class GuestRead(AutoSchema):
    """[回傳格式] 受邀者資訊（含 token，host 自己複製連結用）"""

    id: int
    token: str
    guest_label: str | None
    status: str
    created_at: datetime
