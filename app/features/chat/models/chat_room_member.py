from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.user.models import User


class ChatRoomMember(Base, TimestampMixin):
    """聊天室成員；created_at 即為加入時間，不另開 joined_at。"""

    __tablename__ = "chat_room_members"
    __table_args__ = (
        UniqueConstraint("room_id", "user_id", name="uq_chat_room_members_room_user"),
        UniqueConstraint("room_id", "display_name", name="uq_chat_room_members_room_display_name"),
        {"comment": "聊天室成員表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    room_id: Mapped[int] = mapped_column(
        ForeignKey("chat_rooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬房間ID",
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="成員使用者ID",
    )
    display_name: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="房間內顯示名稱；未設定前不可發言，房間內需唯一"
    )
    banned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True, comment="被房主移除時間 (NULL 代表未被封鎖)"
    )

    user: Mapped[User] = relationship(lazy="raise")
