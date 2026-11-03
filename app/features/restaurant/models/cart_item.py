from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.restaurant.models.cart import Cart
    from app.features.restaurant.models.meal_session_item import MealSessionItem


class CartItem(Base, TimestampMixin):
    """購物車明細：一道菜在購物車中的份數；購物車有效時就是一筆 Reservation（issue #22）。

    數量設成 0 時刪除這一列，所以 DB 只允許正數；單一菜色上限 99 只在 API 檢查。
    """

    __tablename__ = "restaurant_cart_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_restaurant_cart_item_quantity_positive"),
        # 以 cart_id 開頭，同時供「依購物車查詢明細」使用，不另建索引
        UniqueConstraint("cart_id", "meal_session_item_id", name="uq_restaurant_cart_item_session_item"),
        {"comment": "購物車明細：一道菜在購物車中的份數；有效購物車的明細計入保留量"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    cart_id: Mapped[int] = mapped_column(
        ForeignKey("restaurant_carts.id", ondelete="CASCADE"), nullable=False, comment="購物車ID"
    )
    # 後臺移除備料量時，只有過期或已結束購物車的舊明細會留著，一併刪除（issue #22 規則 9）
    meal_session_item_id: Mapped[int] = mapped_column(
        ForeignKey("restaurant_meal_session_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="餐次備料量ID (計算保留量時依此彙總)",
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, comment="份數")

    cart: Mapped[Cart] = relationship(back_populates="items", lazy="raise")
    meal_session_item: Mapped[MealSessionItem] = relationship(foreign_keys=[meal_session_item_id], lazy="raise")
