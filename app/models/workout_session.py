from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User
    from .workout_set import WorkoutSet


class WorkoutSession(Base, TimestampMixin):
    __tablename__ = "workout_sessions"
    __table_args__ = ({"comment": "訓練場次 (Workout Header)"},)

    # =========================
    # 主鍵與外鍵
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID"
    )

    # =========================
    # 訓練資訊
    # =========================
    title: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="訓練標題 (如: 週一推胸日)")
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="訓練筆記/心得")
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
        comment="開始時間"
    )
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="結束時間")

    # =========================
    # Relationships
    # =========================
    user: Mapped[User] = relationship("User", lazy="joined")

    sets: Mapped[list[WorkoutSet]] = relationship(
        "WorkoutSet",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="WorkoutSet.set_order"
    )
