from datetime import datetime, timedelta

from app.core.exceptions import (
    NotFoundError,
    OrderStateConflictError,
    PaymentAttemptsExhaustedError,
    PaymentWindowClosedError,
)
from app.features.shop.constants import PAYMENT_MAX_ATTEMPTS, PAYMENT_START_CUTOFF_MINUTES
from app.features.shop.models import Order, ProductVariant
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.schemas.order_schema import OrderDetailRead, OrderLineRead
from app.shared.constants import OrderStatus
from app.utils.date_utils import now_utc


def is_variant_purchasable(variant: ProductVariant) -> bool:
    """Cart 與 Checkout 共用同一可購買規則；呼叫端須載入商品及分類。"""
    product = variant.product
    return (
        product.deleted_at is None
        and product.is_listed
        and product.category.is_active
        and variant.deleted_at is None
        and variant.is_listed
    )


def to_order_detail(order: Order) -> OrderDetailRead:
    """Checkout 與 Order 查詢共用；呼叫端須載入 lines 與 payments。"""
    lines = [
        OrderLineRead(
            id=line.id,
            variant_id=line.product_variant_id,
            product_name=line.product_name,
            variant_name=line.product_variant_name,
            unit_price=line.unit_price,
            quantity=line.quantity,
            line_total=line.unit_price * line.quantity,
        )
        for line in sorted(order.lines, key=lambda line: line.id)
    ]
    computed = {"lines", "can_start_payment", "latest_payment_status"}
    values = {name: getattr(order, name) for name in OrderDetailRead.model_fields if name not in computed}
    latest = max(order.payments, key=lambda payment: (payment.created_at, payment.id), default=None)
    return OrderDetailRead.model_validate(
        values
        | {
            "lines": lines,
            "can_start_payment": get_payment_start_conflict(order, at=now_utc()) is None,
            "latest_payment_status": latest.status if latest is not None else None,
        }
    )


async def load_and_expire_order(repo: OrderRepository, order_number: str, *, user_id: int | None) -> tuple[Order, bool]:
    """共用 Order 鎖定與 lazy expiry；是否 commit 由呼叫端依操作結果決定。"""
    order = await repo.get_detail(order_number, user_id=user_id)
    if order is None:
        raise NotFoundError(message="找不到該訂單")
    return order, await expire_order(repo, order)


async def expire_order(repo: OrderRepository, order: Order) -> bool:
    """呼叫端須先鎖住 Order；所有路徑共用相同的 lazy expiry 規則。"""
    changed = order.status == OrderStatus.PENDING_PAYMENT and order.payment_deadline <= now_utc()
    if changed:
        await repo.update_instance(order, {"status": OrderStatus.EXPIRED})
    return changed


def get_payment_start_conflict(
    order: Order, *, at: datetime
) -> OrderStateConflictError | PaymentWindowClosedError | PaymentAttemptsExhaustedError | None:
    """唯一的可付款規則；None 表示允許，呼叫端須載入 payments。"""
    if order.status != OrderStatus.PENDING_PAYMENT:
        return OrderStateConflictError(data={"status": order.status, "fulfilment_status": order.fulfilment_status})
    if order.payment_deadline - at <= timedelta(minutes=PAYMENT_START_CUTOFF_MINUTES):
        return PaymentWindowClosedError()
    if len(order.payments) >= PAYMENT_MAX_ATTEMPTS:
        return PaymentAttemptsExhaustedError()
    return None
