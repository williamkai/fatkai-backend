from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, Field, model_validator

from app.features.date_invite.constants import INVITE_LOCATIONS_MAX_ITEMS, INVITE_STYLE_EXTRA_MAX_BYTES
from app.features.date_invite.schemas.guest_schema import GuestRead
from app.features.date_invite.schemas.location_schema import LocationRead
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import DateInviteStatus, DateInviteStyle, DateInviteTimePeriod
from app.shared.schema_validators import reject_explicit_null_fields
from app.utils.date_utils import now_utc


def _validate_style_extra_size(value: dict[str, Any]) -> dict[str, Any]:
    """依 UTF-8 JSON 位元組限制訪客端會收到的風格設定。"""
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("style_extra 必須是有效的 JSON 物件") from exc
    if len(encoded) > INVITE_STYLE_EXTRA_MAX_BYTES:
        raise ValueError(f"style_extra 不可超過 {INVITE_STYLE_EXTRA_MAX_BYTES} bytes")
    return value


InviteStyleExtra = Annotated[dict[str, Any], AfterValidator(_validate_style_extra_size)]


class InviteLocationInput(AutoSchema):
    """[建立／新增候選地點請求用] 任務底下勾選的候選地點"""

    location_id: int = Field(..., description="地點庫ID")
    custom_message: str | None = Field(None, max_length=1000, description="訪客選中此地點時額外顯示的客製化文字")


class InviteCreate(AutoSchema):
    """[建立請求] 建立約會邀請任務"""

    title: str = Field(..., min_length=1, max_length=200, description="任務標題")
    available_start_at: AwareDatetime = Field(..., description="可赴約時間區間起，須含時區")
    available_end_at: AwareDatetime = Field(..., description="可赴約時間區間迄，須含時區")
    expires_at: AwareDatetime = Field(..., description="邀請連結有效期限，須含時區")
    locations: list[InviteLocationInput] = Field(
        ..., min_length=1, max_length=INVITE_LOCATIONS_MAX_ITEMS, description="候選地點清單（最多 20 個）"
    )
    style: DateInviteStyle = Field(
        DateInviteStyle.NORMAL, description="任務風格，前端依此決定訪客表單頁面的呈現方式與流程"
    )
    style_extra: InviteStyleExtra | None = Field(
        None, description="風格專屬的額外參數，UTF-8 JSON 最多 16384 bytes（例如 cute 風格的對話式問題設定）"
    )

    @model_validator(mode="after")
    def validate_schedule(self) -> InviteCreate:
        if self.available_end_at <= self.available_start_at:
            raise ValueError("available_end_at 必須晚於 available_start_at")
        if self.expires_at <= now_utc():
            raise ValueError("expires_at 必須晚於現在時間")
        if self.available_end_at <= now_utc():
            raise ValueError("available_end_at 不可早於現在")
        location_ids = [loc.location_id for loc in self.locations]
        if len(location_ids) != len(set(location_ids)):
            raise ValueError("locations 不可包含重複的 location_id")
        return self


class InviteUpdate(AutoSchema):
    """[更新請求] 修改約會邀請任務 (僅 status=open 時可用；不含候選地點，要換地點請重建任務)"""

    title: str | None = Field(
        None, min_length=1, max_length=200, description="任務標題", json_schema_extra=omit_null_in_json_schema
    )
    available_start_at: AwareDatetime | None = Field(
        None, description="可赴約時間區間起，須含時區", json_schema_extra=omit_null_in_json_schema
    )
    available_end_at: AwareDatetime | None = Field(
        None, description="可赴約時間區間迄，須含時區", json_schema_extra=omit_null_in_json_schema
    )
    expires_at: AwareDatetime | None = Field(
        None, description="邀請連結有效期限，須含時區", json_schema_extra=omit_null_in_json_schema
    )
    style: DateInviteStyle | None = Field(
        None,
        description="任務風格，前端依此決定訪客表單頁面的呈現方式與流程",
        json_schema_extra=omit_null_in_json_schema,
    )
    style_extra: InviteStyleExtra | None = Field(
        None, description="風格專屬的額外參數，UTF-8 JSON 最多 16384 bytes；可傳 null 清空"
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> InviteUpdate:
        reject_explicit_null_fields(self, ("title", "available_start_at", "available_end_at", "expires_at", "style"))
        if self.expires_at is not None and self.expires_at <= now_utc():
            raise ValueError("expires_at 必須晚於現在時間")
        return self


class InviteLocationContentUpdate(AutoSchema):
    """[批次更新請求的單筆元素] 修改單一候選地點的客製化文案"""

    invite_location_id: int = Field(..., description="要修改文案的候選地點ID")
    custom_message: str | None = Field(
        None, max_length=1000, description="訪客選中此地點時額外顯示的客製化文字；可傳 null 清空"
    )


class InviteLocationsBatchUpdate(AutoSchema):
    """[批次更新請求] 修改任務底下候選地點的客製化文案／顯示順序

    僅 status=open 時可用；不含換地點，換地點請重建任務。
    """

    locations: list[InviteLocationContentUpdate] | None = Field(
        None, max_length=INVITE_LOCATIONS_MAX_ITEMS, description="要修改文案的候選地點；只需帶有變動的那幾筆"
    )
    order: list[int] | None = Field(
        None,
        max_length=INVITE_LOCATIONS_MAX_ITEMS,
        description="候選地點的新顯示順序，須為此任務底下全部候選地點ID的排列（缺一不可、不可重複）",
    )

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> InviteLocationsBatchUpdate:
        if self.locations is None and self.order is None:
            raise ValueError("locations 與 order 至少需提供一項")
        return self


class InviteLocationRead(AutoSchema):
    """[回傳格式] 任務底下的候選地點"""

    id: int
    location: LocationRead
    custom_message: str | None
    is_finalized: bool
    sort_order: int

    @model_validator(mode="before")
    @classmethod
    def prefer_finalized_snapshot(cls, data: Any) -> Any:
        """定案地點顯示定案當下的快照，不受之後修改地點庫的影響；沒有快照的舊資料退回即時地點。"""
        snapshot = getattr(data, "location_snapshot", None)
        if getattr(data, "is_finalized", False) and snapshot:
            return {
                "id": data.id,
                "location": snapshot,
                "custom_message": data.custom_message,
                "is_finalized": True,
                "sort_order": data.sort_order,
            }
        return data


class InviteRead(AutoSchema):
    """[回傳格式] 約會邀請任務詳細資訊"""

    id: int
    title: str
    status: DateInviteStatus
    available_start_at: datetime
    available_end_at: datetime
    expires_at: datetime
    finalized_date: date | None
    finalized_period: DateInviteTimePeriod | None
    style: DateInviteStyle
    style_extra: dict[str, Any] | None
    locations: list[InviteLocationRead]
    guests: list[GuestRead]
    created_at: datetime
    updated_at: datetime


class InviteListRead(AutoSchema):
    """[回傳格式] 約會邀請任務列表精簡版"""

    id: int
    title: str
    status: DateInviteStatus
    available_start_at: datetime
    available_end_at: datetime
    expires_at: datetime
    finalized_date: date | None
    finalized_period: DateInviteTimePeriod | None
    style: DateInviteStyle
    created_at: datetime
