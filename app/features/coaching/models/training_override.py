from __future__ import annotations

from datetime import date

from sqlalchemy import Date, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.features.coaching.constants import TRAINING_NOTE_MAX_LENGTH, TRAINING_TITLE_MAX_LENGTH
from app.features.coaching.models._training_set import TrainingSetMixin, training_set_checks


class TrainingOverride(Base, TimestampMixin, SoftDeleteMixin):
    """某段關係在某個臺北曆日的特別安排，整天取代週期計畫該天（不是加在後面）。

    note 就是教練說明為何特別安排的備註，學員端會顯示。同一關係同一日期最多一筆有效。
    """

    __tablename__ = "training_overrides"
    __table_args__ = (
        Index(
            "uq_training_overrides_active_date",
            "relationship_id",
            "override_date",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "指導關係的特別安排（整天取代週期計畫）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    relationship_id: Mapped[int] = mapped_column(
        ForeignKey("coaching_relationships.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬指導關係ID",
    )
    override_date: Mapped[date] = mapped_column(Date, nullable=False, comment="特別安排的臺北曆日")
    title: Mapped[str | None] = mapped_column(String(TRAINING_TITLE_MAX_LENGTH), nullable=True, comment="標題")
    note: Mapped[str | None] = mapped_column(
        String(TRAINING_NOTE_MAX_LENGTH), nullable=True, comment="特別安排的說明備註"
    )

    sets: Mapped[list[TrainingOverrideSet]] = relationship(
        back_populates="override",
        cascade="all, delete-orphan",
        order_by="TrainingOverrideSet.set_order",
        lazy="raise",
    )


class TrainingOverrideSet(Base, TrainingSetMixin):
    __tablename__ = "training_override_sets"
    __table_args__ = (
        UniqueConstraint("override_id", "set_order", name="uq_training_override_sets_order"),
        *training_set_checks("training_override_sets"),
        {"comment": "特別安排的組數目標"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    override_id: Mapped[int] = mapped_column(
        ForeignKey("training_overrides.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬特別安排ID",
    )

    override: Mapped[TrainingOverride] = relationship(back_populates="sets", lazy="raise")
