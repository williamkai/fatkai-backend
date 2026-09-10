from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.fitness.models import Exercise, WorkoutSession


class WorkoutSet(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "workout_sets"
    __table_args__ = ({"comment": "訓練組數 (Workout Detail)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    session_id: Mapped[int] = mapped_column(
        ForeignKey("workout_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬場次ID",
    )
    exercise_id: Mapped[int] = mapped_column(
        ForeignKey("exercises.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="動作ID",
    )
    set_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False, comment="排序順序")
    weight: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.00"), nullable=False, comment="重量 (kg)")
    reps: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="次數")
    rpe: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True, comment="自覺強度 (RPE 1-10)")
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="休息秒數")

    session: Mapped[WorkoutSession] = relationship(back_populates="sets", lazy="raise")
    exercise: Mapped[Exercise] = relationship(lazy="raise")

    @property
    def exercise_name(self) -> str:
        return self.exercise.name if self.exercise else "未知動作"

    @property
    def exercise_part(self) -> str | None:
        return self.exercise.part if self.exercise else None

    @property
    def exercise_image_url(self) -> str | None:
        return self.exercise.image_url if self.exercise else None
