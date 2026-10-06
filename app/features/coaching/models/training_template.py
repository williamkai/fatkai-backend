from __future__ import annotations

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.features.coaching.constants import TRAINING_NOTE_MAX_LENGTH, TRAINING_TITLE_MAX_LENGTH
from app.features.coaching.models._training_set import TrainingSetMixin, training_set_checks


class TrainingTemplate(Base, TimestampMixin, SoftDeleteMixin):
    """教練的訓練模板庫：跨學員重用，只有教練本人可見。

    建立計畫格子或特別安排時是「複製快照」，之後模板修改或刪除都不影響已複製的內容。
    version 是內容版本（PATCH 以 expected_version 比對，不符回 409）。
    """

    __tablename__ = "training_templates"
    __table_args__ = (
        Index("ix_training_templates_coach_deleted", "coach_user_id", "deleted_at"),
        {"comment": "教練訓練模板庫"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    coach_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="擁有者（教練）User ID",
    )
    title: Mapped[str | None] = mapped_column(String(TRAINING_TITLE_MAX_LENGTH), nullable=True, comment="模板標題")
    note: Mapped[str | None] = mapped_column(String(TRAINING_NOTE_MAX_LENGTH), nullable=True, comment="模板備註")
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False, comment="內容版本")

    sets: Mapped[list[TrainingTemplateSet]] = relationship(
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="TrainingTemplateSet.set_order",
        lazy="raise",
    )


class TrainingTemplateSet(Base, TrainingSetMixin):
    __tablename__ = "training_template_sets"
    __table_args__ = (
        UniqueConstraint("template_id", "set_order", name="uq_training_template_sets_order"),
        *training_set_checks("training_template_sets"),
        {"comment": "訓練模板的組數目標"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    template_id: Mapped[int] = mapped_column(
        ForeignKey("training_templates.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="所屬模板ID",
    )

    template: Mapped[TrainingTemplate] = relationship(back_populates="sets", lazy="raise")
