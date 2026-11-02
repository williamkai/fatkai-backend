from sqlalchemy import CheckConstraint, Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin

# 單列設定的固定主鍵；migration 以此 id 寫入預設列，Repository 以此 id 讀取
RESTAURANT_SETTINGS_ID = 1


class RestaurantSettings(Base, TimestampMixin):
    """餐廳設定：所有訂購餐次共用的一組營運設定（issue #20，設計稿 3.1）。

    只有一列，由 migration 建立；CHECK `id = 1` 擋住第二列。
    可調範圍只在 API 檢查，DB 只確保大於 0，之後改範圍不用 migration。
    修改只影響之後建立的購物車：`expires_at`／`hold_until` 在建立當下算好存入。
    """

    __tablename__ = "restaurant_settings"
    __table_args__ = (
        # 與 RESTAURANT_SETTINGS_ID 一致
        CheckConstraint("id = 1", name="ck_restaurant_settings_single_row"),
        CheckConstraint("cart_hold_minutes > 0", name="ck_restaurant_settings_cart_hold_minutes_positive"),
        CheckConstraint("payment_grace_minutes > 0", name="ck_restaurant_settings_payment_grace_minutes_positive"),
        CheckConstraint(
            "max_active_carts_per_user > 0", name="ck_restaurant_settings_max_active_carts_per_user_positive"
        ),
        CheckConstraint(
            "max_cart_quantity_per_user > 0", name="ck_restaurant_settings_max_cart_quantity_per_user_positive"
        ),
        {"comment": "餐廳設定：購物車保留時長、付款緩衝與每人上限；只有一列"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, comment="主鍵ID (固定為 1)")
    cart_hold_minutes: Mapped[int] = mapped_column(
        Integer, server_default=text("20"), nullable=False, comment="購物車保留時長 (分鐘)；第一份餐點加入起算"
    )
    payment_grace_minutes: Mapped[int] = mapped_column(
        Integer, server_default=text("5"), nullable=False, comment="付款緩衝 (分鐘)；按「去付款」後延長的保留時間"
    )
    max_active_carts_per_user: Mapped[int] = mapped_column(
        Integer, server_default=text("3"), nullable=False, comment="每人同時有效的購物車數"
    )
    max_cart_quantity_per_user: Mapped[int] = mapped_column(
        Integer, server_default=text("10"), nullable=False, comment="每人所有有效購物車的份數合計上限"
    )
