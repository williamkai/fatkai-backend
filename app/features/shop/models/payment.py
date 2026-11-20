from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.shared.constants import PaymentStatus

if TYPE_CHECKING:
    from app.features.shop.models.order import Order


class Payment(Base, TimestampMixin):
    __tablename__ = "shop_payments"
    __table_args__ = (
        UniqueConstraint("merchant_trade_no", name="uq_shop_payment_merchant_trade_no"),
        CheckConstraint("amount >= 1", name="ck_shop_payment_amount_min"),
        CheckConstraint(
            f"status IN ({', '.join(repr(status.value) for status in PaymentStatus)})",
            name="ck_shop_payment_status",
        ),
        CheckConstraint("NOT needs_refund OR status = 'succeeded'", name="ck_shop_payment_needs_refund_succeeded"),
        Index(
            "uq_shop_payment_order_pending",
            "order_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        {"comment": "Payment 永久金流紀錄：保留每次付款嘗試與綠界通知，Unapplied Payment 標記需退款"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    order_id: Mapped[int] = mapped_column(
        ForeignKey("shop_orders.id", ondelete="RESTRICT"), nullable=False, index=True, comment="訂單ID"
    )
    merchant_trade_no: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="Shop 發給金流業者的我方交易編號"
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False, comment="付款金額 (新台幣整數元，至少 1 元)")
    status: Mapped[str] = mapped_column(
        String(20),
        default=PaymentStatus.PENDING.value,
        server_default=PaymentStatus.PENDING.value,
        nullable=False,
        index=True,
        comment="付款嘗試狀態 (ADR-0016)",
    )
    needs_refund: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
        comment="是否需退款 (Unapplied Payment)",
    )
    provider_trade_no: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="金流業者的交易編號")
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="金流業者回報的付款時間 (UTC)"
    )
    provider_payload: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True, comment="金流業者通知的原始欄位"
    )

    order: Mapped[Order] = relationship(back_populates="payments", lazy="raise")
