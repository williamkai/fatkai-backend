from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User

class UserProfile(Base, TimestampMixin):
    __tablename__ = "user_profiles" # 建議用複數
    __table_args__ = ({"comment": "使用者詳細個資表"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        comment="關聯的使用者ID"
    )

    nickname: Mapped[str | None] = mapped_column(String(50), comment="暱稱")
    gender: Mapped[str | None] = mapped_column(String(10), comment="性別")
    birthday: Mapped[date | None] = mapped_column(Date, comment="生日")
    avatar_url: Mapped[str | None] = mapped_column(String(255), comment="大頭貼")

    user: Mapped[User] = relationship(back_populates="profile")
