from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.nutrition.models.food_item import FoodItem
    from app.features.nutrition.models.food_vendor import FoodVendor


class FoodVendorItem(Base, TimestampMixin):
    """食物在某廠商買得到的關聯（多對多中間表）；廠商專屬的商品代碼與原始分類放這裡。"""

    __tablename__ = "food_vendor_items"
    __table_args__ = (
        Index("uq_food_vendor_item_food_vendor", "food_item_id", "vendor_id", unique=True),
        Index(
            "uq_food_vendor_item_code",
            "vendor_id",
            "vendor_product_code",
            unique=True,
            postgresql_where=text("vendor_product_code IS NOT NULL"),
        ),
        {"comment": "食物與販售廠商的關聯：同一個食物可在多個廠商買得到"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    food_item_id: Mapped[int] = mapped_column(
        ForeignKey("food_items.id", ondelete="CASCADE"), index=True, nullable=False, comment="食物ID"
    )
    vendor_id: Mapped[int] = mapped_column(
        ForeignKey("food_vendors.id", ondelete="RESTRICT"), index=True, nullable=False, comment="廠商ID"
    )
    vendor_product_code: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="廠商自己的商品代碼 (例如全家 CMNO)，匯入時判斷身分用"
    )
    vendor_category_raw: Mapped[str | None] = mapped_column(
        String(50), nullable=True, comment="廠商原始分類名稱 (僅保存，不用於篩選)"
    )

    food_item: Mapped[FoodItem] = relationship(back_populates="vendor_items", lazy="raise")
    vendor: Mapped[FoodVendor] = relationship(lazy="raise")
