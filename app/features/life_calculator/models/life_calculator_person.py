from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.user.models import User


class LifeCalculatorPerson(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    """人生計算器追蹤對象（自己與家人），供計算剩餘天數/週數視覺化使用。"""

    __tablename__ = "life_calculator_people"
    __table_args__ = (
        Index("ix_life_calculator_people_user_id", "user_id"),
        {"comment": "人生計算器追蹤對象表（自己與家人）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="關聯使用者ID（追蹤名單的擁有者）",
    )
    relation_label: Mapped[str] = mapped_column(String(50), nullable=False, comment="關係/稱謂，例如：自己、媽媽、阿公")
    birthday: Mapped[date] = mapped_column(Date, nullable=False, comment="生日")
    gender: Mapped[str | None] = mapped_column(
        String(10), nullable=True, comment="性別 (M/F/O)，供之後平均餘命查表使用"
    )
    expected_age: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="手動覆寫的預計壽命（歲）；NULL 代表前端改用內政部簡易生命表的性別平均餘命預設值",
    )

    user: Mapped[User] = relationship(lazy="raise")
