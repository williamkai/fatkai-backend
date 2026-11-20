from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import ANY, AsyncMock, call

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    NotFoundError,
    OrderStateConflictError,
    PaymentAttemptsExhaustedError,
    PaymentWindowClosedError,
    ServiceUnavailableError,
)
from app.features.shop.constants import (
    PAYMENT_DESCRIPTION,
    PAYMENT_ITEM_NAME,
    PAYMENT_NOTIFY_PATH,
    PAYMENT_RESULT_PATH,
)
from app.features.shop.models import Order
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.repositories.payment_repo import PaymentRepository
from app.features.shop.services.payment_service import PaymentService
from app.features.shop.utils import get_payment_start_conflict
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.integrations.ecpay.schemas import PaymentForm
from app.shared.constants import OrderFulfilmentStatus, OrderStatus, PaymentStatus
from tests.utility.factory import build_shop_order, build_shop_payment

pytestmark = [pytest.mark.unit]
_NOW = datetime(2026, 11, 13, 6, tzinfo=UTC)
_NUMBER = "SH20261113ABCDEFGH"


@dataclass
class PaymentContext:
    service: PaymentService
    session: AsyncMock
    orders: AsyncMock
    payments: AsyncMock
    client: AsyncMock
    order: Order


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.features.shop.utils.now_utc", lambda: _NOW)
    monkeypatch.setattr("app.features.shop.services.payment_service.now_utc", lambda: _NOW)


def _context(*, count: int = 0, **overrides: Any) -> PaymentContext:
    session, orders = AsyncMock(spec=AsyncSession), AsyncMock(spec=OrderRepository)
    payments, client = AsyncMock(spec=PaymentRepository), AsyncMock(spec=ECPayPaymentClient)
    order = build_shop_order(
        user_id=7,
        **{"id": 11, "order_number": _NUMBER, "payment_deadline": _NOW + timedelta(hours=24), **overrides},
    )
    order.payments = [build_shop_payment(order_id=order.id, status=PaymentStatus.SUPERSEDED) for _ in range(count)]
    orders.get_detail.return_value = order
    client.build_checkout_form.return_value = _form()
    return PaymentContext(PaymentService(session, orders, payments, client), session, orders, payments, client, order)


def _form() -> PaymentForm:
    return PaymentForm.model_validate(
        {
            "action_url": "https://payment.example/checkout",
            "fields": {
                "MerchantID": "3002607",
                "MerchantTradeNo": f"{_NUMBER}01",
                "MerchantTradeDate": "2026/11/13 14:00:00",
                "TotalAmount": 280,
                "TradeDesc": "訂單付款",
                "ItemName": f"訂單 {_NUMBER}",
                "ReturnURL": "https://example.test/notify",
                "OrderResultURL": "https://example.test/result",
                "CheckMacValue": "A" * 64,
            },
        }
    )


async def test_start_payment_given_first_attempt_will_use_suffix_01_order_total_and_commit_once() -> None:
    ctx = _context(total=1234)
    result = await ctx.service.start_payment(7, _NUMBER)
    ctx.orders.get_detail.assert_awaited_once_with(_NUMBER, user_id=7)
    ctx.payments.create.assert_awaited_once_with(
        {"order_id": 11, "merchant_trade_no": f"{_NUMBER}01", "amount": 1234, "status": PaymentStatus.PENDING}
    )
    assert result.action_url == _form().action_url and result.fields == _form().fields
    ctx.session.commit.assert_awaited_once()


async def test_start_payment_given_previous_pending_will_supersede_before_inserting_suffix_02() -> None:
    ctx = _context(count=1)
    ctx.order.payments[0].status = PaymentStatus.PENDING
    await ctx.service.start_payment(7, _NUMBER)
    assert ctx.payments.mock_calls == [call.supersede_pending(11), call.create(ANY)]
    assert ctx.payments.create.await_args.args[0]["merchant_trade_no"] == f"{_NUMBER}02"
    ctx.session.commit.assert_awaited_once()


async def test_payment_repository_given_supersede_then_create_will_flush_before_insert_without_commit() -> None:
    db = AsyncMock(spec=AsyncSession)
    repo = PaymentRepository(db)
    await repo.supersede_pending(11)
    await repo.create({"order_id": 11, "merchant_trade_no": f"{_NUMBER}02", "amount": 280})
    statement = db.execute.await_args.args[0]
    assert statement.compile().params == {
        "order_id_1": 11,
        "status_1": PaymentStatus.PENDING,
        "status": PaymentStatus.SUPERSEDED,
    }
    assert db.mock_calls.index(call.flush()) < next(
        index for index, entry in enumerate(db.mock_calls) if entry[0] == "add"
    )
    assert db.flush.await_count == 2
    db.commit.assert_not_awaited()


async def test_start_payment_given_payable_order_will_build_form_with_feature_text_and_callback_urls() -> None:
    ctx = _context()
    await ctx.service.start_payment(7, _NUMBER)
    base = f"{str(settings.SERVER.base_url).rstrip('/')}{settings.API_V1_STR}"
    ctx.client.build_checkout_form.assert_called_once_with(
        trade_no=f"{_NUMBER}01",
        trade_at=_NOW,
        amount=ctx.order.total,
        description=PAYMENT_DESCRIPTION,
        item_name=PAYMENT_ITEM_NAME.format(order_number=_NUMBER),
        return_url=f"{base}{PAYMENT_NOTIFY_PATH}",
        order_result_url=f"{base}{PAYMENT_RESULT_PATH}",
    )
    assert _NUMBER in ctx.client.build_checkout_form.call_args.kwargs["item_name"]


async def test_start_payment_given_missing_order_will_raise_not_found_without_writes() -> None:
    ctx = _context()
    ctx.orders.get_detail.return_value = None
    with pytest.raises(NotFoundError, match="找不到該訂單"):
        await ctx.service.start_payment(7, _NUMBER)
    ctx.payments.supersede_pending.assert_not_awaited()
    ctx.payments.create.assert_not_awaited()
    ctx.session.commit.assert_not_awaited()


@pytest.mark.parametrize("status", [OrderStatus.PAID, OrderStatus.CANCELLED, OrderStatus.EXPIRED])
async def test_start_payment_given_final_order_will_raise_state_conflict_without_writes(status: OrderStatus) -> None:
    ctx = _context(status=status)
    with pytest.raises(OrderStateConflictError) as error:
        await ctx.service.start_payment(7, _NUMBER)
    assert error.value.data == {"status": status, "fulfilment_status": OrderFulfilmentStatus.UNFULFILLED}
    assert get_payment_start_conflict(ctx.order, at=_NOW) is not None
    ctx.payments.supersede_pending.assert_not_awaited()
    ctx.client.build_checkout_form.assert_not_called()
    ctx.session.commit.assert_not_awaited()


@pytest.mark.parametrize("remaining_seconds", [1, 1799, 1800])
async def test_start_payment_given_at_most_30_minutes_will_reject_and_require_new_order(remaining_seconds: int) -> None:
    ctx = _context(payment_deadline=_NOW + timedelta(seconds=remaining_seconds))
    with pytest.raises(PaymentWindowClosedError, match="重新下單") as error:
        await ctx.service.start_payment(7, _NUMBER)
    assert (error.value.status_code, error.value.code) == (409, "SHOP_PAYMENT_WINDOW_CLOSED")
    assert isinstance(get_payment_start_conflict(ctx.order, at=_NOW), PaymentWindowClosedError)
    ctx.payments.supersede_pending.assert_not_awaited()
    ctx.payments.create.assert_not_awaited()
    ctx.session.commit.assert_not_awaited()


async def test_start_payment_given_just_over_30_minutes_will_allow_payment() -> None:
    ctx = _context(payment_deadline=_NOW + timedelta(minutes=30, microseconds=1))
    assert get_payment_start_conflict(ctx.order, at=_NOW) is None
    await ctx.service.start_payment(7, _NUMBER)
    ctx.payments.create.assert_awaited_once()
    ctx.session.commit.assert_awaited_once()


async def test_start_payment_given_98_attempts_will_allow_suffix_99() -> None:
    ctx = _context(count=98)
    assert get_payment_start_conflict(ctx.order, at=_NOW) is None
    await ctx.service.start_payment(7, _NUMBER)
    assert ctx.payments.create.await_args.args[0]["merchant_trade_no"] == f"{_NUMBER}99"
    ctx.session.commit.assert_awaited_once()


async def test_start_payment_given_99_attempts_will_reject_and_require_new_order() -> None:
    ctx = _context(count=99)
    with pytest.raises(PaymentAttemptsExhaustedError, match="重新下單") as error:
        await ctx.service.start_payment(7, _NUMBER)
    assert (error.value.status_code, error.value.code) == (409, "SHOP_PAYMENT_ATTEMPTS_EXHAUSTED")
    assert isinstance(get_payment_start_conflict(ctx.order, at=_NOW), PaymentAttemptsExhaustedError)
    ctx.payments.supersede_pending.assert_not_awaited()
    ctx.payments.create.assert_not_awaited()
    ctx.session.commit.assert_not_awaited()


@pytest.mark.parametrize("overdue_seconds", [0, 1])
async def test_start_payment_given_newly_expired_order_will_commit_expiry_before_raising(overdue_seconds: int) -> None:
    ctx = _context(payment_deadline=_NOW - timedelta(seconds=overdue_seconds))

    async def expire(order: Order, values: dict[str, Any]) -> Order:
        for name, value in values.items():
            setattr(order, name, value)
        return order

    ctx.orders.update_instance.side_effect = expire
    with pytest.raises(OrderStateConflictError) as error:
        await ctx.service.start_payment(7, _NUMBER)
    assert error.value.data["status"] == OrderStatus.EXPIRED
    ctx.orders.update_instance.assert_awaited_once_with(ctx.order, {"status": OrderStatus.EXPIRED})
    ctx.session.commit.assert_awaited_once()
    ctx.payments.create.assert_not_awaited()


async def test_start_payment_given_missing_payment_settings_will_propagate_before_any_payment_write() -> None:
    ctx = _context(count=1)
    ctx.client.build_checkout_form.side_effect = ServiceUnavailableError(message="線上付款尚未設定")
    with pytest.raises(ServiceUnavailableError, match="線上付款尚未設定"):
        await ctx.service.start_payment(7, _NUMBER)
    ctx.payments.supersede_pending.assert_not_awaited()
    ctx.payments.create.assert_not_awaited()
    ctx.session.commit.assert_not_awaited()
