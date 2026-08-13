from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.user.models import User


class ChatRoom(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "chat_rooms"
    __table_args__ = ({"comment": "聊天室房間表"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="房主ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="房間名稱")
    is_public: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False, comment="是否公開（免密碼即可加入）"
    )
    password_hash: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="加入密碼雜湊（bcrypt）；公開房間為 NULL"
    )

    owner: Mapped[User] = relationship(lazy="raise")
