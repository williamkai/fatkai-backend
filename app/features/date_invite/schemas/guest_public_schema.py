from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import DateInviteStyle, DateInviteTimePeriod


class GuestView(StrEnum):
    """訪客端目前應顯示的畫面（純 API 回應判別值，非 DB 欄位，不放進 app/shared/constants.py）"""

    EXPIRED = "expired"
    FORM = "form"
    FINALIZED_RSVP = "finalized_rsvp"
    FINALIZED_CONFIRMED = "finalized_confirmed"
    WITHDRAWN = "withdrawn"
    TRIP_RECAP = "trip_recap"


class TimeSlotInput(AutoSchema):
    """複選時段的單一元素（提交用）"""

    date: date_type = Field(..., description="日期")
    period: DateInviteTimePeriod = Field(..., description="時段")


class TimeSlotRead(AutoSchema):
    """複選時段的單一元素（回傳用）"""

    date: date_type
    period: DateInviteTimePeriod


class GuestLocationRead(AutoSchema):
    """[回傳格式] 訪客端看到的地點；刻意不含 Host 私人的 note 與內部的 image_file_id"""

    id: int
    name: str
    address: str | None
    image_url: str | None
    map_url: str | None


class GuestInviteLocationRead(AutoSchema):
    """訪客端看到的候選地點"""

    id: int
    location: GuestLocationRead
    custom_message: str | None


class GuestViewRead(AutoSchema):
    """[回傳格式] 訪客端目前狀態畫面；前端純粹依 view 切換要渲染的元件，不自行判斷時間"""

    view: GuestView
    title: str | None = None
    style: DateInviteStyle | None = None
    style_extra: dict[str, Any] | None = None
    available_start_at: datetime | None = None
    available_end_at: datetime | None = None
    locations: list[GuestInviteLocationRead] = Field(default_factory=list)
    selected_location_id: int | None = None
    selected_time_slots: list[TimeSlotRead] = Field(default_factory=list)
    message: str | None = None
    finalized_location: GuestLocationRead | None = None
    finalized_date: date_type | None = None
    finalized_period: DateInviteTimePeriod | None = None


class GuestResponseSubmit(AutoSchema):
    """[請求] 訪客定案前提交/覆蓋自己的偏好，或直接表示不參加"""

    attending: bool = Field(..., description="是否參加")
    selected_location_id: int | None = Field(None, description="選擇的候選地點ID（attending=True 時必填）")
    selected_time_slots: list[TimeSlotInput] = Field(
        default_factory=list,
        max_length=10,
        description="複選的日期＋時段清單（attending=True 時必填且不可為空）",
    )
    message: str | None = Field(
        None, max_length=500, description="訪客文字回覆／建議（attending 為 True 或 False 皆可填）"
    )

    @model_validator(mode="after")
    def validate_attending_payload(self) -> GuestResponseSubmit:
        if self.attending:
            if self.selected_location_id is None or not self.selected_time_slots:
                raise ValueError("attending=True 時必須提供 selected_location_id 與至少一筆 selected_time_slots")
            slot_keys = [(slot.date, slot.period) for slot in self.selected_time_slots]
            if len(slot_keys) != len(set(slot_keys)):
                raise ValueError("selected_time_slots 不可包含重複的日期與時段")
        elif self.selected_location_id is not None or self.selected_time_slots:
            raise ValueError("attending=False 時不可提供 selected_location_id 或 selected_time_slots")
        return self


class GuestRsvpRequest(AutoSchema):
    """[請求] 定案後，訪客確認出席或撤回"""

    attending: bool = Field(..., description="是否出席最終定案結果")
