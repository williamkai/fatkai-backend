from __future__ import annotations
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User
    from .food_item import FoodItem


class DietLog(Base, TimestampMixin):
    __tablename__ = "diet_logs"
    __table_args__ = ({"comment": "飲食紀錄 (快照模式)"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)

    # 原始食物 (設為 SET NULL，因為如果食物被(軟)刪除，紀錄還在)
    food_item_id: Mapped[int | None] = mapped_column(ForeignKey("food_items.id", ondelete="SET NULL"))

    meal_type: Mapped[int] = mapped_column(Integer, comment="餐別")
    serving_count: Mapped[float] = mapped_column(Float, default=1.0, comment="份數")
    record_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, comment="紀錄時間")

    # --- 快照 (Snapshot) ---
    snapshot_food_name: Mapped[str] = mapped_column(String(100), comment="快照:名稱")
    snapshot_brand: Mapped[str | None] = mapped_column(String(50), comment="快照:品牌")
    snapshot_unit: Mapped[str | None] = mapped_column(String(20), comment="快照:單位")

    logged_calories: Mapped[float] = mapped_column(Float, default=0.0, comment="計算後熱量")
    logged_protein: Mapped[float] = mapped_column(Float, default=0.0, comment="計算後蛋白質")
    logged_fat: Mapped[float] = mapped_column(Float, default=0.0, comment="計算後脂肪")
    logged_carbs: Mapped[float] = mapped_column(Float, default=0.0, comment="計算後碳水")
    logged_sodium: Mapped[float] = mapped_column(Float, default=0.0, comment="計算後鈉")

    # 關聯
    user: Mapped["User"] = relationship("User")
    food_item: Mapped["FoodItem"] = relationship("FoodItem")