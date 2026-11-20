from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.features.shop.constants import PRODUCT_NAME_MAX_LENGTH

if TYPE_CHECKING:
    from app.features.shop.models.product_category import ProductCategory
    from app.features.shop.models.product_image import ProductImage
    from app.features.shop.models.product_variant import ProductVariant


class Product(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "shop_products"
    __table_args__ = ({"comment": "商品：Shop 的展示頁，本身沒有價格；實際被購買的是底下的商品規格"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    category_id: Mapped[int] = mapped_column(
        ForeignKey("shop_product_categories.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="商品分類ID",
    )
    name: Mapped[str] = mapped_column(String(PRODUCT_NAME_MAX_LENGTH), nullable=False, comment="商品名稱")
    description: Mapped[str] = mapped_column(
        Text, default="", server_default=text("''"), nullable=False, comment="商品描述 (純文字)"
    )
    # 下架與刪除是兩回事：下架可再上架，刪除 (deleted_at) 則不再出現於任何清單
    is_listed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True, nullable=False, comment="是否上架"
    )

    category: Mapped[ProductCategory] = relationship(lazy="raise")
    variants: Mapped[list[ProductVariant]] = relationship(
        back_populates="product", order_by="ProductVariant.sort_order", lazy="raise"
    )
    images: Mapped[list[ProductImage]] = relationship(
        back_populates="product", order_by="ProductImage.sort_order", lazy="raise"
    )
