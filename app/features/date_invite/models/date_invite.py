from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.shared.constants import DateInviteStatus, DateInviteStyle, DateInviteTimePeriod

if TYPE_CHECKING:
    from app.features.date_invite.models.date_invite_guest import DateInviteGuest
    from app.features.date_invite.models.date_invite_location import DateInviteLocation
    from app.features.user.models import User


class DateInvite(Base, TimestampMixin, SoftDeleteMixin):
    """約會邀請任務主表：可邀多位訪客參加同一場活動，定案後大家一起參加（非淘汰式，不是從訪客中選一人）。

    定案結果拆兩處存，皆避免與其他表互指造成建表循環依賴：
    - 地點：DateInviteLocation.is_finalized（該任務底下至多一筆，見其 partial unique index）
    - 時間：本表的 finalized_date／finalized_period（單一結果，用純量欄位；
      訪客回覆是複選清單，見 DateInviteResponse.selected_time_slots）
    """

    __tablename__ = "date_invites"
    __table_args__ = (
        Index("ix_date_invites_host_created", "host_user_id", "created_at"),
        {"comment": "約會邀請任務主表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    host_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="建立者ID",
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="任務標題")
    status: Mapped[str] = mapped_column(
        String(20),
        default=DateInviteStatus.OPEN.value,
        server_default=DateInviteStatus.OPEN.value,
        nullable=False,
        index=True,
        comment=f"任務狀態 ({'/'.join(s.value for s in DateInviteStatus)})",
    )
    available_start_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="可赴約時間區間起，供訪客在此區間內選擇實際時間",
    )
    available_end_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="可赴約時間區間迄",
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="邀請連結有效期限；超過此時間所有訪客 token 一律視為過期",
    )
    finalized_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        comment="定案後的赴約日期，host 綜合所有訪客回覆後決定；status=finalized 時應有值",
    )
    finalized_period: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        comment=f"定案後的赴約時段 ({'/'.join(p.value for p in DateInviteTimePeriod)})；status=finalized 時應有值",
    )
    style: Mapped[str] = mapped_column(
        String(20),
        default=DateInviteStyle.NORMAL.value,
        server_default=DateInviteStyle.NORMAL.value,
        nullable=False,
        comment=(f"任務風格 ({'/'.join(s.value for s in DateInviteStyle)})；前端依此決定訪客表單頁面的呈現方式與流程"),
    )
    style_extra: Mapped[dict[str, object] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="風格專屬的額外參數，結構依 style 而定；新增風格參數不應再變更表結構",
    )

    host: Mapped[User] = relationship(lazy="raise")
    locations: Mapped[list[DateInviteLocation]] = relationship(
        back_populates="invite",
        cascade="all, delete-orphan",
        order_by="DateInviteLocation.sort_order, DateInviteLocation.id",
        lazy="raise",
    )
    guests: Mapped[list[DateInviteGuest]] = relationship(
        back_populates="invite",
        cascade="all, delete-orphan",
        lazy="raise",
    )
