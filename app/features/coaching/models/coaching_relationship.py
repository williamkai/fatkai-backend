from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


class CoachingRelationship(Base, TimestampMixin):
    """教練（coach）對學員（trainee）的有方向指導關係；created_at 即成立時間。

    同一有方向的 User 組合同時只准一段有效關係（ended_at IS NULL），但學員可有多位教練、
    教練可有多位學員，且兩人可互相指導（兩列方向相反）。解除後不復活，重新綁定須新邀請建新列。
    """

    __tablename__ = "coaching_relationships"
    __table_args__ = (
        CheckConstraint("coach_user_id <> trainee_user_id", name="ck_coaching_relationships_distinct_users"),
        CheckConstraint(
            "(ended_at IS NULL) = (ended_by_user_id IS NULL)",
            name="ck_coaching_relationships_ended_pair",
        ),
        CheckConstraint(
            "ended_by_user_id IS NULL OR ended_by_user_id IN (coach_user_id, trainee_user_id)",
            name="ck_coaching_relationships_ended_by_participant",
        ),
        CheckConstraint("ended_at IS NULL OR ended_at >= created_at", name="ck_coaching_relationships_ended_after"),
        Index(
            "uq_coaching_relationships_active_pair",
            "coach_user_id",
            "trainee_user_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        {"comment": "教練與學員的指導關係"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    coach_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="教練 User ID",
    )
    trainee_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="學員 User ID",
    )
    consent_version: Mapped[int] = mapped_column(Integer, nullable=False, comment="學員同意時的同意文案版本")
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="解除時間 (NULL 代表仍有效)",
    )
    ended_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
        comment="解除者 User ID（教練或學員）",
    )
