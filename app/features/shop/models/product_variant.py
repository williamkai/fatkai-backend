from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.features.shop.constants import PRODUCT_VARIANT_MIN_PRICE, PRODUCT_VARIANT_NAME_MAX_LENGTH

if TYPE_CHECKING:
    from app.features.shop.models.product import Product


class ProductVariant(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "shop_product_variants"
    __table_args__ = (
        CheckConstraint(f"price >= {PRODUCT_VARIANT_MIN_PRICE}", name="ck_shop_product_variant_price_min"),
        # 同一商品內規格名稱不可重複；已刪除的規格不佔用名稱
        Index(
            "uq_shop_product_variant_product_name_active",
            "product_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_shop_product_variant_product_order", "product_id", "sort_order"),
        {"comment": "商品規格：實際被購買的對象，各有名稱與價格；只有一種規格的商品也有一列"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    product_id: Mapped[int] = mapped_column(
        ForeignKey("shop_products.id", ondelete="RESTRICT"),
        nullable=False,
        comment="商品ID",
    )
    name: Mapped[str] = mapped_column(String(PRODUCT_VARIANT_NAME_MAX_LENGTH), nullable=False, comment="規格名稱")
    price: Mapped[int] = mapped_column(Integer, nullable=False, comment="價格 (新台幣整數元)")
    is_listed: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False, comment="是否上架 (商品也上架時才可購買)"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大)"
    )

    product: Mapped[Product] = relationship(back_populates="variants", lazy="raise")
