from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.features.coaching.constants import (
    TRAINING_NOTE_MAX_LENGTH,
    TRAINING_TITLE_MAX_LENGTH,
    WEEKDAY_MAX,
    WEEKDAY_MIN,
)
from app.features.coaching.models._training_set import TrainingSetMixin, training_set_checks


class TrainingProgram(Base, TimestampMixin, SoftDeleteMixin):
    """某段指導關係的週期計畫（週一到週日）；一段關係同時最多一個啟用中的計畫，換計畫即取代。

    關係解除後失效但不刪列（保留歷史）。version 是內容版本，PATCH 以 expected_version 比對。
    """

    __tablename__ = "training_programs"
    __table_args__ = (
        Index(
            "uq_training_programs_active_relationship",
            "relationship_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "指導關係的週期計畫"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    relationship_id: Mapped[int] = mapped_column(
        ForeignKey("coaching_relationships.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬指導關係ID",
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False, comment="內容版本")

    days: Mapped[list[TrainingProgramDay]] = relationship(
        back_populates="program",
        cascade="all, delete-orphan",
        order_by="TrainingProgramDay.weekday",
        lazy="raise",
    )


class TrainingProgramDay(Base):
    """週期計畫的某一天；只保存有內容的格子，沒有列代表休息。內容是建立時複製的快照，不引用模板。"""

    __tablename__ = "training_program_days"
    __table_args__ = (
        UniqueConstraint("program_id", "weekday", name="uq_training_program_days_weekday"),
        CheckConstraint(
            f"weekday >= {WEEKDAY_MIN} AND weekday <= {WEEKDAY_MAX}",
            name="ck_training_program_days_weekday_range",
        ),
        {"comment": "週期計畫的某一天（ISO 星期，週一=1）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    program_id: Mapped[int] = mapped_column(
        ForeignKey("training_programs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬計畫ID",
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False, comment="ISO 星期（週一=1…週日=7）")
    title: Mapped[str | None] = mapped_column(String(TRAINING_TITLE_MAX_LENGTH), nullable=True, comment="當天標題")
    note: Mapped[str | None] = mapped_column(String(TRAINING_NOTE_MAX_LENGTH), nullable=True, comment="當天備註")

    program: Mapped[TrainingProgram] = relationship(back_populates="days", lazy="raise")
    sets: Mapped[list[TrainingProgramDaySet]] = relationship(
        back_populates="day",
        cascade="all, delete-orphan",
        order_by="TrainingProgramDaySet.set_order",
        lazy="raise",
    )


class TrainingProgramDaySet(Base, TrainingSetMixin):
    __tablename__ = "training_program_day_sets"
    __table_args__ = (
        UniqueConstraint("day_id", "set_order", name="uq_training_program_day_sets_order"),
        *training_set_checks("training_program_day_sets"),
        {"comment": "週期計畫某一天的組數目標"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    day_id: Mapped[int] = mapped_column(
        ForeignKey("training_program_days.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬計畫日ID",
    )

    day: Mapped[TrainingProgramDay] = relationship(back_populates="sets", lazy="raise")
