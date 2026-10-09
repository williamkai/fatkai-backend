from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.shared.constants import VendorChannel


class FoodVendor(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "food_vendors"
    __table_args__ = (
        Index(
            "uq_food_vendor_name_active",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "食物廠商：食物的販售通路或來源（全家、7-11、早餐店等），僅 Admin 維護"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    code: Mapped[str] = mapped_column(
        String(30), unique=True, nullable=False, comment="穩定代碼 (匯入時指定廠商用，例如 family_mart)"
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="顯示名稱")
    channel: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        comment=f"通路類型 ({'/'.join(c.value for c in VendorChannel)})",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False, comment="是否啟用 (停用後不可再被選用)"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="顯示排序 (小到大)"
    )
