from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .food_item import FoodItem
    from .user import User


class DietLog(Base, TimestampMixin):
    __tablename__ = "diet_logs"
    __table_args__ = ({"comment": "飲食紀錄表 (快照模式)"},)

    # =========================
    # 主鍵與外鍵
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID"
    )
    food_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("food_items.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="原始食物ID (若原始食物刪除則為NULL)"
    )

    # =========================
    # 紀錄情境 (Context)
    # =========================
    meal_type: Mapped[int] = mapped_column(
        Integer,
        index=True,
        nullable=False,
        comment="時段 (1:早餐, 2:午餐, 3:晚餐, 4:點心)"
    )
    record_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
        comment="飲食時間點"
    )
    serving_count: Mapped[float] = mapped_column(Float, default=1.0, nullable=False, comment="攝取份數")

    # =========================
    # 快照資料 (Snapshot)
    # =========================
    snapshot_food_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="快照:食物名稱")
    snapshot_brand: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="快照:品牌")
    snapshot_unit: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="快照:單位")

    # =========================
    # 計算後總值 (Calculated)
    # =========================
    logged_calories: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="總熱量 (kcal)")
    logged_protein: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="總蛋白質 (g)")
    logged_fat: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="總脂肪 (g)")
    logged_carbs: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="總碳水 (g)")
    logged_sodium: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="總鈉 (mg)")

    # =========================
    # Relationships
    # =========================
    user: Mapped[User] = relationship("User", lazy="joined")
    food_item: Mapped[FoodItem] = relationship("FoodItem", lazy="joined")
