from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin


class FoodCategory(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "food_categories"
    __table_args__ = (
        Index(
            "uq_food_category_name_active",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "食物分類：系統自有、與廠商無關的食物種類（飯糰、飲料等），僅 Admin 維護"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, comment="穩定代碼 (例如 rice_roll)")
    name: Mapped[str] = mapped_column(String(30), nullable=False, comment="顯示名稱")
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False, comment="是否啟用 (停用後不可再被選用)"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大)"
    )
