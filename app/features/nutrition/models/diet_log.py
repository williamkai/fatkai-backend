from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import MealType

if TYPE_CHECKING:
    from app.features.nutrition.models import FoodItem
    from app.features.user.models import User


class DietLog(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "diet_logs"
    __table_args__ = (
        CheckConstraint("logged_calories >= 0", name="ck_diet_log_logged_calories_non_negative"),
        CheckConstraint("logged_protein >= 0", name="ck_diet_log_logged_protein_non_negative"),
        CheckConstraint("logged_fat >= 0", name="ck_diet_log_logged_fat_non_negative"),
        CheckConstraint("logged_carbs >= 0", name="ck_diet_log_logged_carbs_non_negative"),
        CheckConstraint("logged_sodium >= 0", name="ck_diet_log_logged_sodium_non_negative"),
        CheckConstraint(
            "meal_type IN ('breakfast', 'lunch', 'dinner', 'snack')",
            name="ck_diet_log_meal_type",
        ),
        Index("ix_diet_log_user_record_at", "user_id", "record_at"),
        Index("ix_diet_log_user_meal", "user_id", "meal_type"),
        {"comment": "飲食紀錄表 (快照模式)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    food_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="原始食物ID (食物刪除後為 NULL，歷史快照仍保留)",
    )
    meal_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment=f"餐別 ({'/'.join(m.value for m in MealType)})",
    )
    record_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="飲食時間點")
    serving_count: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("1.00"), server_default="1.00", nullable=False, comment="攝取份數"
    )
    snapshot_food_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="快照:食物名稱")
    snapshot_brand: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="快照:品牌")
    snapshot_unit: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="快照:單位")
    logged_calories: Mapped[Decimal] = mapped_column(
        Numeric(10, 1), default=Decimal("0.0"), nullable=False, comment="總熱量 (kcal)"
    )
    logged_protein: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="總蛋白質 (g)"
    )
    logged_fat: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="總脂肪 (g)"
    )
    logged_carbs: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0.00"), nullable=False, comment="總碳水 (g)"
    )
    logged_sodium: Mapped[Decimal] = mapped_column(
        Numeric(10, 0), default=Decimal("0"), nullable=False, comment="總鈉 (mg)"
    )

    user: Mapped[User] = relationship(lazy="raise")
    food_item: Mapped[FoodItem | None] = relationship(lazy="raise")
