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
    __table_args__ = ({"comment": "訓練組數 (Detail)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    session_id: Mapped[int] = mapped_column(
        ForeignKey("workout_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercises.id"),
        index=True,
        nullable=False
    )

    set_order: Mapped[int] = mapped_column(Integer, default=1, comment="排序")
    weight: Mapped[float] = mapped_column(Float, default=0.0, comment="重量")
    reps: Mapped[int] = mapped_column(Integer, default=0, comment="次數")
    rpe: Mapped[float | None] = mapped_column(Float, comment="RPE")
    rest_seconds: Mapped[int | None] = mapped_column(Integer, comment="休息秒數")

    session: Mapped["WorkoutSession"] = relationship("WorkoutSession", back_populates="sets")
    exercise: Mapped["Exercise"] = relationship("Exercise", lazy="joined")