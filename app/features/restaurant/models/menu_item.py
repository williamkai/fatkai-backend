from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource


class MenuItem(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "restaurant_menu_items"
    __table_args__ = (
        CheckConstraint("price > 0", name="ck_restaurant_menu_item_price_positive"),
        CheckConstraint("calories >= 0", name="ck_restaurant_menu_item_calories_non_negative"),
        CheckConstraint("protein >= 0", name="ck_restaurant_menu_item_protein_non_negative"),
        CheckConstraint("fat >= 0", name="ck_restaurant_menu_item_fat_non_negative"),
        CheckConstraint("carbohydrates >= 0", name="ck_restaurant_menu_item_carbohydrates_non_negative"),
        CheckConstraint("sodium >= 0", name="ck_restaurant_menu_item_sodium_non_negative"),
        Index(
            "uq_restaurant_menu_item_name_active",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "餐廳菜色 (Menu Item)：每份價格與營養素由餐廳自行核算保存，僅 Admin 維護"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="菜色名稱")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="菜色說明")
    # 整數元：綠界 TotalAmount 只收整數
    price: Mapped[int] = mapped_column(Integer, nullable=False, comment="每份價格 (整數元)")
    # 營養素精度與 FoodItem、DietLog 的 logged_* 相同，之後 Order 快照與換算不必轉精度
    calories: Mapped[Decimal] = mapped_column(Numeric(10, 1), nullable=False, comment="每份熱量 (kcal)")
    protein: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, comment="每份蛋白質 (g)")
    fat: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, comment="每份脂肪 (g)")
    carbohydrates: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, comment="每份碳水 (g)")
    sodium: Mapped[Decimal] = mapped_column(Numeric(10, 0), nullable=False, comment="每份鈉 (mg)")
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
        comment="是否啟用 (停用後不可再加入訂購餐次，已加入者不受影響)",
    )
    image_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="代表圖片檔案ID",
    )

    image_file: Mapped[FileResource | None] = relationship(foreign_keys=[image_file_id], lazy="raise")

    @property
    def image_url(self) -> str | None:
        """回傳已載入的代表圖片公開網址；沒有圖片時為 None。"""
        if self.image_file_id is not None and self.image_file is not None:
            return self.image_file.url
        return None
