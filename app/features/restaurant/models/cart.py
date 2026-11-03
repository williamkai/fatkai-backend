from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import CartStatus

if TYPE_CHECKING:
    from app.features.restaurant.models.cart_item import CartItem
    from app.features.restaurant.models.meal_session import MealSession


class Cart(Base, TimestampMixin):
    """購物車：一位 User 在一個訂購餐次中暫時保留的餐點，整台共用一個到期時間（issue #22）。

    「有效」= active 且現在早於 expires_at，由 Repository 以同一個條件判斷；過期不靠排程改狀態。
    expires_at 在建立時算好，之後改保留時長或收單截止都不回頭改（issue #22 規則 7）。
    """

    __tablename__ = "restaurant_carts"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'abandoned')", name="ck_restaurant_cart_status"),
        # 每人每餐次最多一台 active；過期的 active 由下次加入時先轉 abandoned 再建新車（issue #22 規則 3）
        Index(
            "uq_restaurant_cart_active_per_session",
            "user_id",
            "meal_session_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        {"comment": "購物車：User 在訂購餐次中暫時保留的餐點；有效與否由 status 與 expires_at 於讀取時判斷"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True, comment="使用者ID"
    )
    meal_session_id: Mapped[int] = mapped_column(
        ForeignKey("restaurant_meal_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="訂購餐次ID (取消餐次時依此結束購物車)",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=CartStatus.ACTIVE.value,
        server_default=CartStatus.ACTIVE.value,
        nullable=False,
        comment=f"狀態 ({'/'.join(s.value for s in CartStatus)})",
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, comment="保留到期時間 (第一份加入時起算，不超過收單截止)"
    )

    meal_session: Mapped[MealSession] = relationship(foreign_keys=[meal_session_id], lazy="raise")
    items: Mapped[list[CartItem]] = relationship(back_populates="cart", lazy="raise", passive_deletes=True)
