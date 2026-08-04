from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import ActivityLevel, BodyGoalType

if TYPE_CHECKING:
    from app.features.user.models import User


class BodyMetricLog(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "body_metric_logs"
    __table_args__ = (
        # 排除已軟刪除的列，否則使用者刪除某天紀錄後無法重新建立同一天
        # （比照 finance_categories 的 uq_finance_category_user_root，見 migration fe923af69393）。
        Index(
            "uq_body_metric_user_date",
            "user_id",
            "record_date",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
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
    weight: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, comment="體重 (kg)")
    height: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True, comment="身高 (cm)")
    body_fat: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True, comment="體脂率 (%)")
    activity_level: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        comment=f"活動量等級 ({'/'.join(a.value for a in ActivityLevel)})",
    )
    bmr: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True, comment="基礎代謝率快照 (kcal)")
    tdee: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True, comment="總熱量消耗快照 (kcal)")
    calorie_offset: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False, comment="熱量缺口快照 (kcal，建立時從 UserProfile 帶入)"
    )
    goal_type: Mapped[str] = mapped_column(
        String(10),
        default=BodyGoalType.MAINTAIN,
        server_default=BodyGoalType.MAINTAIN,
        nullable=False,
        comment=(f"飲食目標快照s ({'/'.join(g.value for g in BodyGoalType)})，建立後一般測量更新不覆寫"),
    )
    target_calories: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 0), nullable=True, comment="目標熱量快照 (kcal) = max(tdee + calorie_offset, bmr)"
    )

    user: Mapped[User] = relationship(back_populates="metric_logs", lazy="raise")
