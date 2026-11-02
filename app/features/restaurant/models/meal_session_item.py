from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.restaurant.models.menu_item import MenuItem


class MealSessionItem(Base, TimestampMixin):
    """餐次備料量：一道 Menu Item 在指定訂購餐次的可售份數（issue #19）。

    不軟刪除：只有沒人購買或保留時才能移除，沒有歷史要留。
    「減少不得低於已售」只在 Service 檢查，不放 CHECK：第 7 批無法供餐取消的調降不受這條限制。
    """

    __tablename__ = "restaurant_meal_session_items"
    __table_args__ = (
        CheckConstraint("capacity >= 0", name="ck_restaurant_meal_session_item_capacity_non_negative"),
        CheckConstraint("sold_qty >= 0", name="ck_restaurant_meal_session_item_sold_qty_non_negative"),
        # 同一餐次每道菜最多一筆；以 meal_session_id 開頭，同時供「依餐次查詢」使用，不另建索引
        UniqueConstraint("meal_session_id", "menu_item_id", name="uq_restaurant_meal_session_item_menu_item"),
        {"comment": "餐次備料量：Menu Item 在指定訂購餐次的可售份數；午餐與晚餐各自設定"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    meal_session_id: Mapped[int] = mapped_column(
        ForeignKey("restaurant_meal_sessions.id", ondelete="CASCADE"),
        nullable=False,
        comment="訂購餐次ID",
    )
    menu_item_id: Mapped[int] = mapped_column(
        ForeignKey("restaurant_menu_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Menu Item ID (刪除 Menu Item 前查詢是否仍被今天或之後的餐次使用)",
    )
    # API 份數下限為 1；DB 允許 0，留給第 7 批無法供餐取消調降
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, comment="餐次備料量 (可售份數)")
    sold_qty: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False, comment="已售份數 (付款成功時累加)"
    )
    is_open_for_new: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
        comment="是否開放新增 (false 為停止新增；已加入購物車與已售者不受影響)",
    )

    menu_item: Mapped[MenuItem] = relationship(foreign_keys=[menu_item_id], lazy="raise")
