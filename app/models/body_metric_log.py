from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import ActivityLevel
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class BodyMetricLog(Base, TimestampMixin):
    __tablename__ = "body_metric_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "record_date", name="uq_body_metric_user_date"),
        Index("ix_body_metric_user_date", "user_id", "record_date"),
        {"comment": "身體數據紀錄表 (用於追蹤體重、體脂、計算TDEE)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="關聯使用者ID",
    )

    record_date: Mapped[date] = mapped_column(Date, nullable=False, comment="紀錄日期")

    weight: Mapped[float] = mapped_column(Float, nullable=False, comment="體重 (kg)")
    height: Mapped[float | None] = mapped_column(Float, nullable=True, comment="身高 (cm)")
    body_fat: Mapped[float | None] = mapped_column(Float, nullable=True, comment="體脂率 (%)")

    # comment 自動列出所有合法值，不需手動維護
    activity_level: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        comment=f"活動量等級 ({'/'.join(a.value for a in ActivityLevel)})",
    )

    bmr: Mapped[float | None] = mapped_column(Float, nullable=True, comment="基礎代謝率快照 (kcal)")
    tdee: Mapped[float | None] = mapped_column(Float, nullable=True, comment="總熱量消耗快照 (kcal)")

    user: Mapped[User] = relationship("User", back_populates="metric_logs", lazy="selectin")
