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
    __table_args__ = ({"comment": "訓練場次 (Header)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)

    title: Mapped[str | None] = mapped_column(String(100), comment="標題")
    note: Mapped[str | None] = mapped_column(Text, comment="筆記")
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, comment="開始時間")
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="結束時間")

    user: Mapped["User"] = relationship("User")
    # 刪除場次時，底下的組數(Sets)一併刪除
    sets: Mapped[list["WorkoutSet"]] = relationship(
        "WorkoutSet",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="WorkoutSet.set_order"
    )