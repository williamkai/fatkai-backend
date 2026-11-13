from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.features.shop.constants import (
    PAYMENT_DESCRIPTION,
    PAYMENT_ITEM_NAME,
    PAYMENT_NOTIFY_PATH,
    PAYMENT_RESULT_PATH,
)
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.repositories.payment_repo import PaymentRepository
from app.features.shop.schemas.payment_schema import PaymentStartRead
from app.features.shop.utils import get_payment_start_conflict, load_and_expire_order
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.shared.constants import PaymentStatus
from app.utils.date_utils import now_utc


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
