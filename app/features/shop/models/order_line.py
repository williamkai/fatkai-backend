from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.features.shop.constants import PRODUCT_NAME_MAX_LENGTH, PRODUCT_VARIANT_NAME_MAX_LENGTH

if TYPE_CHECKING:
    from app.features.shop.models.order import Order
    from app.features.shop.models.product_variant import ProductVariant


class OrderLine(Base, TimestampMixin):
    __tablename__ = "shop_order_lines"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_shop_order_line_quantity_min"),
        CheckConstraint("unit_price >= 0", name="ck_shop_order_line_unit_price_min"),
        {"comment": "Order Line 永久紀錄：保留結帳時的商品名稱、規格名稱及單價，規格外鍵僅供追溯"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    order_id: Mapped[int] = mapped_column(
        ForeignKey("shop_orders.id", ondelete="RESTRICT"), nullable=False, index=True, comment="訂單ID"
    )
    product_variant_id: Mapped[int] = mapped_column(
        ForeignKey("shop_product_variants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="商品規格ID (僅供追溯)",
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, comment="購買數量")
    product_name: Mapped[str] = mapped_column(
        String(PRODUCT_NAME_MAX_LENGTH), nullable=False, comment="結帳時的商品名稱"
    )
    product_variant_name: Mapped[str] = mapped_column(
        String(PRODUCT_VARIANT_NAME_MAX_LENGTH), nullable=False, comment="結帳時的規格名稱"
    )
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False, comment="結帳時的單價 (新台幣整數元)")

    order: Mapped[Order] = relationship(back_populates="lines", lazy="raise")
    product_variant: Mapped[ProductVariant] = relationship(lazy="raise")
