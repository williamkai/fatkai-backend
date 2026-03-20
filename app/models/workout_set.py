from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Float, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .exercise import Exercise
    from .workout_session import WorkoutSession


class WorkoutSet(Base, TimestampMixin):
    __tablename__ = "workout_sets"
    __table_args__ = ({"comment": "訓練組數 (Workout Detail)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")

    session_id: Mapped[int] = mapped_column(
        ForeignKey("workout_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬場次ID",
    )
    # 修正：加入 ondelete="RESTRICT"
    # 動作被刪除時不應該連帶刪除歷史訓練組數紀錄
    # RESTRICT 確保有 WorkoutSet 參照的 Exercise 無法被直接刪除（需先軟刪除）
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercises.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="動作ID",
    )

    set_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False, comment="排序順序")
    weight: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="重量 (kg)")
    reps: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="次數")
    rpe: Mapped[float | None] = mapped_column(Float, nullable=True, comment="自覺強度 (RPE 1-10)")
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="休息秒數")

    session: Mapped[WorkoutSession] = relationship("WorkoutSession", back_populates="sets")
    exercise: Mapped[Exercise] = relationship("Exercise", lazy="joined")

    @property
    def exercise_name(self) -> str:
        return self.exercise.name if self.exercise else "未知動作"

    @property
    def exercise_part(self) -> str | None:
        return self.exercise.part if self.exercise else None
