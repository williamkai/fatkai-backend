from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.fitness.models import WorkoutSet
    from app.features.user.models import User


class WorkoutSession(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "workout_sessions"
    __table_args__ = (
        # 列表以 user_id 過濾後依 start_time DESC 排序；複合索引可直接依序讀取，免額外排序
        Index("ix_workout_session_user_start", "user_id", "start_time"),
        {"comment": "訓練場次 (Workout Header)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False, comment="使用者ID"
    )
    title: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="訓練標題 (如: 週一推胸日)")
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="訓練筆記/心得")
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False, comment="開始時間"
    )
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, comment="結束時間")

    user: Mapped[User] = relationship(lazy="raise")
    sets: Mapped[list[WorkoutSet]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="WorkoutSet.set_order",
        lazy="raise",
    )
