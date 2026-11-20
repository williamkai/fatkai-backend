from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.shop.models.product import Product


class ProductImage(Base, TimestampMixin):
    __tablename__ = "shop_product_images"
    __table_args__ = (
        # 同一張圖可掛在多個商品上，但同一商品內不可重複
        UniqueConstraint("product_id", "file_resource_id", name="uq_shop_product_image_product_file"),
        Index("ix_shop_product_image_product_order", "product_id", "sort_order"),
        Index("ix_shop_product_image_file", "file_resource_id"),
        {"comment": "商品圖片關聯表：排序最小者為封面"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    product_id: Mapped[int] = mapped_column(
        ForeignKey("shop_products.id", ondelete="CASCADE"),
        nullable=False,
        comment="商品ID",
    )
    file_resource_id: Mapped[int] = mapped_column(
        ForeignKey("file_resources.id"),
        nullable=False,
        comment="檔案資源ID",
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大，最小者為封面)"
    )

    product: Mapped[Product] = relationship(back_populates="images", lazy="raise")
    file_resource: Mapped[FileResource] = relationship(lazy="raise")
