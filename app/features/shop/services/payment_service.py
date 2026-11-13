from collections.abc import Mapping
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import PaymentNotificationInvalidError
from app.features.shop.constants import (
    PAYMENT_DESCRIPTION,
    PAYMENT_ITEM_NAME,
    PAYMENT_NOTIFY_PATH,
    PAYMENT_RESULT_PATH,
)
from app.features.shop.models import Order, Payment
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.repositories.payment_repo import PaymentRepository
from app.features.shop.schemas.payment_schema import PaymentStartRead
from app.features.shop.utils import expire_order, get_payment_start_conflict, load_and_expire_order
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.integrations.ecpay.schemas import PaymentNotification
from app.shared.constants import OrderStatus, PaymentStatus
from app.utils.date_utils import now_utc


@dataclass(frozen=True)
class PaymentNotificationDecision:
    payment_status: PaymentStatus | None = None
    pay_order: bool = False
    needs_refund: bool = False
    ignored_simulation: bool = False


class PaymentService:
    def __init__(
        self, session: AsyncSession, orders: OrderRepository, payments: PaymentRepository, ecpay: ECPayPaymentClient
    ) -> None:
        self.session, self.orders, self.payments, self.ecpay = session, orders, payments, ecpay

    async def start_payment(self, user_id: int, order_number: str) -> PaymentStartRead:
        order, changed = await load_and_expire_order(self.orders, order_number, user_id=user_id)
        trade_at = now_utc()
        conflict = get_payment_start_conflict(order, at=trade_at)
        if conflict is not None:
            if changed:
                # 拒絕付款仍須保存本次判定的過期狀態，與其他 Order 操作一致。
                await self.session.commit()
            raise conflict
        trade_no = f"{order.order_number}{len(order.payments) + 1:02d}"
        base_url = f"{str(settings.SERVER.base_url).rstrip('/')}{settings.API_V1_STR}"
        # 先驗證金流設定與表單，才取代既有 Payment 或建立新紀錄。
        form = self.ecpay.build_checkout_form(
            trade_no=trade_no,
            trade_at=trade_at,
            amount=order.total,
            description=PAYMENT_DESCRIPTION,
            item_name=PAYMENT_ITEM_NAME.format(order_number=order.order_number),
            return_url=f"{base_url}{PAYMENT_NOTIFY_PATH}",
            order_result_url=f"{base_url}{PAYMENT_RESULT_PATH}",
        )
        result = PaymentStartRead(action_url=form.action_url, fields=form.fields)
        await self.payments.supersede_pending(order.id)
        await self.payments.create(
            {
                "order_id": order.id,
                "merchant_trade_no": trade_no,
                "amount": order.total,
                "status": PaymentStatus.PENDING,
            }
        )
        await self.session.commit()
        return result

    async def handle_notification(self, raw: Mapping[str, str]) -> None:
        notification = self.ecpay.parse_notification(raw)
        found = await self._require_payment(notification.merchant_trade_no)
        order = await self.orders.get_for_payment(found.order_id)
        payment = await self._require_payment(notification.merchant_trade_no, for_update=True)
        production = settings.MODE == "production"
        # 正式環境的模擬通知不得連帶寫入 lazy expiry。
        if not (notification.simulated and production):
            await expire_order(self.orders, order)
        decision = decide_payment_notification(notification, payment, order, production=production)
        await self._apply_notification(notification, payment, order, decision)
        await self.session.commit()

    async def _require_payment(self, trade_no: str, *, for_update: bool = False) -> Payment:
        payment = await self.payments.get_by_trade_no(trade_no, for_update=for_update)
        if payment is None:
            logger.bind(merchant_trade_no=trade_no).error("付款通知找不到 Payment")
            raise PaymentNotificationInvalidError()
        return payment

    async def _apply_notification(
        self, notification: PaymentNotification, payment: Payment, order: Order, decision: PaymentNotificationDecision
    ) -> None:
        log = logger.bind(
            payment_id=payment.id,
            order_id=order.id,
            merchant_trade_no=payment.merchant_trade_no,
            payment_status=payment.status,
            order_status=order.status,
        )
        if decision.ignored_simulation:
            log.warning("正式環境忽略模擬付款通知")
        if decision.payment_status is None:
            return
        values: dict[str, object] = {
            "status": decision.payment_status,
            "provider_trade_no": notification.provider_trade_no,
            "provider_payload": notification.payload,
        }
        if decision.payment_status == PaymentStatus.SUCCEEDED:
            values |= {"needs_refund": decision.needs_refund, "paid_at": notification.paid_at or now_utc()}
        await self.payments.update_instance(payment, values)
        if decision.pay_order:
            await self.orders.update_instance(order, {"status": OrderStatus.PAID})
        if decision.needs_refund:
            log.error("Unapplied Payment，需人工退款")


def decide_payment_notification(
    notification: PaymentNotification, payment: Payment, order: Order, *, production: bool
) -> PaymentNotificationDecision:
    """純決策：業者回報的已付款必須保存，且不得倒退終態。"""
    if notification.simulated and production:
        return PaymentNotificationDecision(ignored_simulation=True)
    if payment.status == PaymentStatus.SUCCEEDED:
        return PaymentNotificationDecision()
    if not notification.paid:
        status = PaymentStatus.FAILED if payment.status != PaymentStatus.FAILED else None
        return PaymentNotificationDecision(payment_status=status)
    needs_refund = notification.amount != payment.amount or order.status != OrderStatus.PENDING_PAYMENT
    return PaymentNotificationDecision(
        payment_status=PaymentStatus.SUCCEEDED, pay_order=not needs_refund, needs_refund=needs_refund
    )
