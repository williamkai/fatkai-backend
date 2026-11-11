from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.features.shop.constants import PRODUCT_CATEGORY_NAME_MAX_LENGTH


class ProductCategory(Base, TimestampMixin):
    __tablename__ = "shop_product_categories"
    __table_args__ = (
        Index("uq_shop_product_category_name", text("lower(name)"), unique=True),
        {"comment": "商品分類：系統自有的單層分類，僅 Admin 維護；底下仍有商品時不可刪除，只能停用"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    name: Mapped[str] = mapped_column(String(PRODUCT_CATEGORY_NAME_MAX_LENGTH), nullable=False, comment="分類名稱")
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False, comment="是否啟用 (停用後不可再被選用)"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大)"
    )
