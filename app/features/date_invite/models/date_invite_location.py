from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.date_invite.models.date_invite import DateInvite
    from app.features.date_invite.models.date_location import DateLocation


class DateInviteLocation(Base, TimestampMixin):
    """DateInvite 與 DateLocation 的多對多關聯（任務底下的候選地點），可附客製化文案。"""

    __tablename__ = "date_invite_locations"
    __table_args__ = (
        UniqueConstraint("invite_id", "location_id", name="uq_date_invite_location_invite_location"),
        Index("ix_date_invite_locations_invite_order", "invite_id", "sort_order"),
        Index(
            "uq_date_invite_locations_finalized_per_invite",
            "invite_id",
            unique=True,
            postgresql_where=text("is_finalized = true"),
        ),
        {"comment": "約會任務關聯的候選地點（多對多）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    invite_id: Mapped[int] = mapped_column(
        ForeignKey("date_invites.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="約會任務ID",
    )
    location_id: Mapped[int] = mapped_column(
        ForeignKey("date_locations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="地點庫ID",
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False, comment="顯示順序")
    is_finalized: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
        comment="是否為此任務最終定案的地點（host 綜合大家回覆後選定，同一任務底下至多一筆）",
    )
    custom_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="訪客選中此地點時，額外顯示的客製化文字（同一地點在不同任務可各自設定不同文案）",
    )

    location_snapshot: Mapped[dict[str, object] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="定案當下的地點資料快照（僅定案那筆有值）；NULL 時退回即時地點",
    )

    invite: Mapped[DateInvite] = relationship(back_populates="locations", lazy="raise")
    location: Mapped[DateLocation] = relationship(lazy="raise")
