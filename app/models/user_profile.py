from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class UserProfile(Base, TimestampMixin):
    __tablename__ = "user_profiles"
    __table_args__ = ({"comment": "使用者詳細個資表 (擴充資訊)"},)

    # =========================
    # 主鍵與外鍵
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
        comment="關聯使用者ID (一對一)",
    )

    # =========================
    # 個人資訊
    # =========================
    nickname: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="暱稱")
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True, comment="申請用途/個人簡介")
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True, comment="性別 (M/F/O)")
    birthday: Mapped[date | None] = mapped_column(Date, nullable=True, comment="生日")
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="大頭貼連結")

    # =========================
    # Relationships
    # =========================
    user: Mapped[User] = relationship("User", back_populates="profile", lazy="joined")
