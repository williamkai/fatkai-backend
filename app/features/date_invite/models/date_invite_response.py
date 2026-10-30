from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.date_invite.models.date_invite_guest import DateInviteGuest
    from app.features.date_invite.models.date_invite_location import DateInviteLocation


class DateInviteResponse(Base, TimestampMixin):
    """訪客送出的回覆內容，與 DateInviteGuest 為 1:1。

    是否同意赴約完全由 DateInviteGuest.status 表達（responded=同意並附選擇／withdrawn=不方便或撤回），
    此表不重複存一個 agreed 欄位，避免出現「responded 但 agreed=false」這種歧義組合。
    """

    __tablename__ = "date_invite_responses"
    __table_args__ = (
        UniqueConstraint("guest_id", name="uq_date_invite_responses_guest"),
        {"comment": "訪客回覆內容"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    guest_id: Mapped[int] = mapped_column(
        ForeignKey("date_invite_guests.id", ondelete="CASCADE"),
        nullable=False,
        comment="受邀者ID",
    )
    selected_location_id: Mapped[int | None] = mapped_column(
        ForeignKey("date_invite_locations.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="選擇的候選地點ID（單選）",
    )
    selected_time_slots: Mapped[list[dict[str, str]] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment=(
            '訪客複選的日期＋時段清單，例如 [{"date": "2026-10-02", "period": "full_day"}]；'
            "date 須落在所屬任務 available_start_at ~ available_end_at 範圍內，period 值域見 DateInviteTimePeriod"
        ),
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="送出時間",
    )
    message: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="訪客文字回覆／建議",
    )
    response_extra: Mapped[dict[str, object] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="回覆的額外參數，結構視需求而定；新增參數不應再變更表結構",
    )

    guest: Mapped[DateInviteGuest] = relationship(back_populates="response", lazy="raise")
    selected_location: Mapped[DateInviteLocation | None] = relationship(lazy="raise")
