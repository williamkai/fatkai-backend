from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import ConvenienceStoreBrand, OrderFulfilmentStatus, OrderStatus, ShippingKind

if TYPE_CHECKING:
    from app.features.shop.models.order_line import OrderLine
    from app.features.shop.models.payment import Payment


class Order(Base, TimestampMixin):
    __tablename__ = "shop_orders"
    __table_args__ = (
        UniqueConstraint("order_number", name="uq_shop_order_order_number"),
        CheckConstraint(
            f"status IN ({', '.join(repr(status.value) for status in OrderStatus)})", name="ck_shop_order_status"
        ),
        CheckConstraint(
            f"fulfilment_status IN ({', '.join(repr(status.value) for status in OrderFulfilmentStatus)})",
            name="ck_shop_order_fulfilment_status",
        ),
        CheckConstraint("subtotal >= 0", name="ck_shop_order_subtotal_min"),
        CheckConstraint("shipping_fee >= 0", name="ck_shop_order_shipping_fee_min"),
        CheckConstraint("total >= 0", name="ck_shop_order_total_min"),
        CheckConstraint("total = subtotal + shipping_fee", name="ck_shop_order_total_sum"),
        CheckConstraint(
            f"shipping_kind IN ({', '.join(repr(kind.value) for kind in ShippingKind)})",
            name="ck_shop_order_shipping_kind",
        ),
        CheckConstraint(
            f"store_brand IN ({', '.join(repr(brand.value) for brand in ConvenienceStoreBrand)})",
            name="ck_shop_order_store_brand",
        ),
        CheckConstraint(
            "(shipping_kind = 'home_delivery' AND postal_code IS NOT NULL AND city IS NOT NULL "
            "AND district IS NOT NULL AND address_line IS NOT NULL AND store_brand IS NULL "
            "AND store_id IS NULL AND store_name IS NULL AND store_address IS NULL) OR "
            "(shipping_kind = 'store_pickup' AND postal_code IS NULL AND city IS NULL "
            "AND district IS NULL AND address_line IS NULL AND store_brand IS NOT NULL "
            "AND store_id IS NOT NULL AND store_name IS NOT NULL AND store_address IS NOT NULL)",
            name="ck_shop_order_shipping_kind_fields",
        ),
        Index("ix_shop_order_user_created", "user_id", "created_at"),
        {"comment": "Order 永久紀錄：付款與履約狀態分開；收件資料及貨運方式保留結帳時的副本"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True, comment="購買者ID"
    )
    order_number: Mapped[str] = mapped_column(String(32), nullable=False, comment="對外訂單編號 (獨立於資料庫主鍵)")
    status: Mapped[str] = mapped_column(
        String(20),
        default=OrderStatus.PENDING_PAYMENT.value,
        server_default=OrderStatus.PENDING_PAYMENT.value,
        nullable=False,
        index=True,
        comment="付款狀態 (ADR-0016)",
    )
    fulfilment_status: Mapped[str] = mapped_column(
        String(20),
        default=OrderFulfilmentStatus.UNFULFILLED.value,
        server_default=OrderFulfilmentStatus.UNFULFILLED.value,
        nullable=False,
        index=True,
        comment="履約狀態 (與付款狀態分開)",
    )
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False, comment="商品小計 (新台幣整數元)")
    shipping_fee: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="結帳運費 (新台幣整數元，已套用免運門檻)"
    )
    total: Mapped[int] = mapped_column(Integer, nullable=False, comment="應付總金額 (新台幣整數元)")
    payment_deadline: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, comment="付款期限 (UTC，結帳後 24 小時)"
    )
    buyer_note: Mapped[str | None] = mapped_column(String(1000), nullable=True, comment="買家備註")
    shipping_method_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="結帳時的貨運方式名稱")
    shipping_kind: Mapped[str] = mapped_column(String(20), nullable=False, comment="結帳時的配送種類")
    recipient_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="結帳時的收件人姓名")
    recipient_phone: Mapped[str] = mapped_column(String(20), nullable=False, comment="結帳時的收件人電話")
    postal_code: Mapped[str | None] = mapped_column(String(6), nullable=True, comment="結帳時的郵遞區號 (僅宅配)")
    city: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="結帳時的縣市 (僅宅配)")
    district: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="結帳時的行政區 (僅宅配)")
    address_line: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="結帳時的詳細地址 (僅宅配)")
    store_brand: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="結帳時的貨運方式與收件門市品牌 (僅超商取貨)"
    )
    store_id: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="結帳時的綠界物流地圖門市代碼")
    store_name: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="結帳時的門市名稱 (僅超商取貨)")
    store_address: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="結帳時的門市地址 (僅超商取貨)"
    )
    tracking_number: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="出貨追蹤單號")
    shipped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="出貨時間 (UTC)"
    )

    lines: Mapped[list[OrderLine]] = relationship(back_populates="order", lazy="raise")
    payments: Mapped[list[Payment]] = relationship(back_populates="order", lazy="raise")
