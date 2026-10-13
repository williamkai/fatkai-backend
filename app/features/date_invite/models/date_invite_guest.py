from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import DateInviteGuestStatus

if TYPE_CHECKING:
    from app.features.date_invite.models.date_invite import DateInvite
    from app.features.date_invite.models.date_invite_response import DateInviteResponse


class DateInviteGuest(Base, TimestampMixin):
    """約會邀請的受邀者，各自持有獨立 token 連結；open 邀請的 token 效期沿用所屬 DateInvite.expires_at，
    過期後訪客端只回 view=expired、不含任何邀請內容；已定案後的 RSVP 不受其限制，僅以定案日期判斷。

    團體活動邀約：同一任務可以同時有多位 CONFIRMED（一起參加同一場定案結果），
    不是淘汰式只留一位，因此刻意不對 status 加唯一性限制。
    """

    __tablename__ = "date_invite_guests"
    __table_args__ = (
        Index("ix_date_invite_guests_invite_status", "invite_id", "status"),
        {"comment": "約會邀請的受邀者（每人一組 token）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    invite_id: Mapped[int] = mapped_column(
        ForeignKey("date_invites.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬約會任務ID",
    )
    token: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=False,
        comment="訪客連結用 token（隨機字串）",
    )
    guest_label: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="建立者自行備註是哪位朋友（訪客不可見）",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=DateInviteGuestStatus.PENDING.value,
        server_default=DateInviteGuestStatus.PENDING.value,
        nullable=False,
        index=True,
        comment=f"受邀者狀態 ({'/'.join(s.value for s in DateInviteGuestStatus)})",
    )

    invite: Mapped[DateInvite] = relationship(back_populates="guests", lazy="raise")
    response: Mapped[DateInviteResponse | None] = relationship(
        back_populates="guest",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="raise",
    )
