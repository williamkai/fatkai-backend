from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock, call

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.providers.services import get_payment_service
from app.api.v1.endpoints.shop.payment import router
from app.core.config import settings
from app.core.exceptions import BusinessError, PaymentNotificationInvalidError
from app.core.exceptions.handler import register_exception_handlers
from app.core.rate_limit import check_rate_limit
from app.database.redis import get_redis
from app.features.shop.models import Order, Payment
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.repositories.payment_repo import PaymentRepository
from app.features.shop.services.payment_service import (
    PaymentNotificationDecision,
    PaymentService,
    decide_payment_notification,
)
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.integrations.ecpay.schemas import PaymentNotification
from app.shared.constants import OrderStatus, PaymentStatus
from app.utils.date_utils import UTC_TZ
from scripts.simulate_shop_payment import _notification_fields, simulate_payment
from tests.utility.factory import build_shop_order, build_shop_payment

pytestmark = pytest.mark.unit
_NOW = datetime(2026, 11, 13, 6, tzinfo=UTC_TZ)
_NUMBER = "SH20261113ABCDEFGH"
_BASE = f"{settings.API_V1_STR}/shop/payments"


@dataclass
class NotificationContext:
    service: PaymentService
    session: AsyncMock
    orders: AsyncMock
    payments: AsyncMock
    client: AsyncMock
    order: Order
    payment: Payment
    calls: Mock


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MODE", "testing")
    monkeypatch.setattr("app.features.shop.utils.now_utc", lambda: _NOW)
    monkeypatch.setattr("app.features.shop.services.payment_service.now_utc", lambda: _NOW)


def _notification(**overrides: Any) -> PaymentNotification:
    return PaymentNotification.model_validate(
        {
            "merchant_trade_no": f"{_NUMBER}01",
            "provider_trade_no": "PROVIDER001",
            "paid": True,
            "rtn_code": 1,
            "rtn_msg": "交易成功",
            "amount": 280,
            "paid_at": _NOW - timedelta(minutes=1),
            "payment_type": "Credit_CreditCard",
            "simulated": False,
            "payload": {"RtnMsg": "  原始空白  ", "StoreID": ""},
            **overrides,
        }
    )


def _context(**order_overrides: Any) -> NotificationContext:
    session, orders = AsyncMock(spec=AsyncSession), AsyncMock(spec=OrderRepository)
    payments, client = AsyncMock(spec=PaymentRepository), AsyncMock(spec=ECPayPaymentClient)
    order = build_shop_order(
        user_id=7,
        **{"id": 11, "order_number": _NUMBER, "payment_deadline": _NOW + timedelta(hours=24), **order_overrides},
    )
    payment = build_shop_payment(order_id=11, id=22, merchant_trade_no=f"{_NUMBER}01", amount=280)
    payments.get_by_trade_no.return_value = payment
    orders.get_for_payment.return_value = order
    client.parse_notification.return_value = _notification()

    async def update(instance: Order | Payment, values: dict[str, Any]) -> Order | Payment:
        for name, value in values.items():
            setattr(instance, name, value)
        return instance

    orders.update_instance.side_effect = payments.update_instance.side_effect = update
    calls = Mock(spec=["orders", "payments", "session", "client"])
    for name, mock in (("orders", orders), ("payments", payments), ("session", session), ("client", client)):
        calls.attach_mock(mock, name)
    return NotificationContext(
        PaymentService(session, orders, payments, client), session, orders, payments, client, order, payment, calls
    )


@pytest.mark.parametrize("order_status", list(OrderStatus))
@pytest.mark.parametrize(
    "payment_status,expected",
    [
        (PaymentStatus.PENDING, PaymentNotificationDecision(payment_status=PaymentStatus.FAILED)),
        (PaymentStatus.SUPERSEDED, PaymentNotificationDecision(payment_status=PaymentStatus.FAILED)),
        (PaymentStatus.FAILED, PaymentNotificationDecision()),
        (PaymentStatus.SUCCEEDED, PaymentNotificationDecision()),
    ],
)
def test_decision_given_unpaid_notification_will_follow_failure_outcome_table(
    order_status: OrderStatus, payment_status: PaymentStatus, expected: PaymentNotificationDecision
) -> None:
    order = build_shop_order(user_id=7, status=order_status)
    payment = build_shop_payment(order_id=11, amount=280, status=payment_status)
    assert decide_payment_notification(_notification(paid=False), payment, order, production=False) == expected
    assert (order.status, payment.status, payment.needs_refund) == (order_status, payment_status, False)


@pytest.mark.parametrize(
    "payment_status,expected",
    [
        (PaymentStatus.PENDING, PaymentNotificationDecision(PaymentStatus.SUCCEEDED, pay_order=True)),
        (PaymentStatus.SUPERSEDED, PaymentNotificationDecision(PaymentStatus.SUCCEEDED, pay_order=True)),
        (PaymentStatus.FAILED, PaymentNotificationDecision(PaymentStatus.SUCCEEDED, pay_order=True)),
        (PaymentStatus.SUCCEEDED, PaymentNotificationDecision()),
    ],
)
def test_decision_given_paid_pending_order_will_follow_success_outcome_table(
    payment_status: PaymentStatus, expected: PaymentNotificationDecision
) -> None:
    order = build_shop_order(user_id=7)
    payment = build_shop_payment(order_id=11, amount=280, status=payment_status)
    assert decide_payment_notification(_notification(), payment, order, production=False) == expected
    assert (order.status, payment.status, payment.needs_refund) == ("pending_payment", payment_status, False)


@pytest.mark.parametrize("order_status", [OrderStatus.PAID, OrderStatus.CANCELLED, OrderStatus.EXPIRED])
@pytest.mark.parametrize("payment_status", [PaymentStatus.PENDING, PaymentStatus.SUPERSEDED, PaymentStatus.FAILED])
def test_decision_given_paid_final_order_will_require_refund(
    order_status: OrderStatus, payment_status: PaymentStatus
) -> None:
    order = build_shop_order(user_id=7, status=order_status)
    payment = build_shop_payment(order_id=11, amount=280, status=payment_status)
    assert decide_payment_notification(
        _notification(), payment, order, production=False
    ) == PaymentNotificationDecision(PaymentStatus.SUCCEEDED, needs_refund=True)
    assert (order.status, payment.status, payment.needs_refund) == (order_status, payment_status, False)


@pytest.mark.parametrize("order_status", list(OrderStatus))
@pytest.mark.parametrize("payment_status", [PaymentStatus.PENDING, PaymentStatus.SUPERSEDED, PaymentStatus.FAILED])
def test_decision_given_paid_amount_mismatch_will_require_refund(
    order_status: OrderStatus, payment_status: PaymentStatus
) -> None:
    order = build_shop_order(user_id=7, status=order_status)
    payment = build_shop_payment(order_id=11, amount=280, status=payment_status)
    decision = decide_payment_notification(_notification(amount=281), payment, order, production=False)
    assert decision == PaymentNotificationDecision(PaymentStatus.SUCCEEDED, needs_refund=True)
    assert (order.status, payment.status, payment.needs_refund) == (order_status, payment_status, False)


@pytest.mark.parametrize("order_status", list(OrderStatus))
@pytest.mark.parametrize("amount", [280, 281])
def test_decision_given_repeated_success_will_ignore_amount_and_preserve_current_state(
    order_status: OrderStatus, amount: int
) -> None:
    order = build_shop_order(user_id=7, status=order_status)
    payment = build_shop_payment(order_id=11, amount=280, status=PaymentStatus.SUCCEEDED, needs_refund=True)
    decision = decide_payment_notification(_notification(amount=amount), payment, order, production=False)
    assert decision == PaymentNotificationDecision()
    assert (order.status, payment.status, payment.needs_refund) == (order_status, "succeeded", True)


@pytest.mark.parametrize("order_status", list(OrderStatus))
@pytest.mark.parametrize("payment_status", list(PaymentStatus))
def test_decision_given_simulated_production_notification_will_change_nothing(
    order_status: OrderStatus, payment_status: PaymentStatus
) -> None:
    decision = decide_payment_notification(
        _notification(simulated=True),
        build_shop_payment(order_id=11, status=payment_status),
        build_shop_order(user_id=7, status=order_status),
        production=True,
    )
    assert decision == PaymentNotificationDecision(ignored_simulation=True)


@pytest.mark.parametrize("paid_at", [_NOW - timedelta(minutes=1), None])
async def test_notification_given_paid_order_will_save_provider_fields_and_commit_once(
    paid_at: datetime | None,
) -> None:
    ctx = _context()
    notification = _notification(paid_at=paid_at, simulated=True)
    ctx.client.parse_notification.return_value = notification
    await ctx.service.handle_notification({"raw": "untouched"})
    assert (ctx.payment.status, ctx.order.status, ctx.payment.needs_refund) == ("succeeded", "paid", False)
    assert ctx.payment.paid_at == (paid_at or _NOW)
    assert ctx.payment.provider_trade_no == notification.provider_trade_no
    assert ctx.payment.provider_payload == notification.payload
    ctx.session.commit.assert_awaited_once()


async def test_notification_given_verified_trade_will_lock_order_before_rereading_payment() -> None:
    ctx = _context()
    await ctx.service.handle_notification({"raw": "untouched"})
    assert ctx.calls.mock_calls[:4] == [
        call.client.parse_notification({"raw": "untouched"}),
        call.payments.get_by_trade_no(f"{_NUMBER}01", for_update=False),
        call.orders.get_for_payment(11),
        call.payments.get_by_trade_no(f"{_NUMBER}01", for_update=True),
    ]
    ctx.session.commit.assert_awaited_once()


@pytest.mark.parametrize("overdue_seconds", [0, 1])
async def test_notification_given_deadline_reached_will_expire_order_and_record_unapplied_payment(
    overdue_seconds: int,
) -> None:
    ctx = _context(payment_deadline=_NOW - timedelta(seconds=overdue_seconds))
    await ctx.service.handle_notification({})
    assert (ctx.order.status, ctx.payment.status, ctx.payment.needs_refund) == ("expired", "succeeded", True)
    ctx.orders.update_instance.assert_awaited_once_with(ctx.order, {"status": OrderStatus.EXPIRED})
    ctx.session.commit.assert_awaited_once()


async def test_notification_given_failed_repeat_will_commit_lazy_expiry_once() -> None:
    ctx = _context(payment_deadline=_NOW)
    ctx.payment.status = PaymentStatus.FAILED
    ctx.client.parse_notification.return_value = _notification(paid=False)
    await ctx.service.handle_notification({})
    assert ctx.order.status == OrderStatus.EXPIRED
    ctx.payments.update_instance.assert_not_awaited()
    ctx.session.commit.assert_awaited_once()


async def test_notification_given_concurrent_success_will_use_locked_payment_state_and_ack() -> None:
    ctx = _context(status=OrderStatus.PAID)
    latest = build_shop_payment(order_id=11, status=PaymentStatus.SUCCEEDED)
    ctx.payments.get_by_trade_no.side_effect = [ctx.payment, latest]
    await ctx.service.handle_notification({})
    ctx.payments.update_instance.assert_not_awaited()
    ctx.orders.update_instance.assert_not_awaited()
    ctx.session.commit.assert_awaited_once()


async def test_notification_given_simulated_production_will_preserve_even_overdue_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _context(payment_deadline=_NOW)
    monkeypatch.setattr(settings, "MODE", "production")
    ctx.client.parse_notification.return_value = _notification(simulated=True)
    await ctx.service.handle_notification({})
    ctx.orders.update_instance.assert_not_awaited()
    ctx.payments.update_instance.assert_not_awaited()
    ctx.session.commit.assert_awaited_once()


async def test_notification_given_unknown_trade_will_raise_without_order_query_or_commit() -> None:
    ctx = _context()
    ctx.payments.get_by_trade_no.return_value = None
    with pytest.raises(PaymentNotificationInvalidError):
        await ctx.service.handle_notification({})
    ctx.orders.get_for_payment.assert_not_awaited()
    ctx.payments.update_instance.assert_not_awaited()
    ctx.session.commit.assert_not_awaited()


async def test_notification_given_invalid_signature_will_reject_before_any_database_call() -> None:
    ctx = _context()
    ctx.client.parse_notification.side_effect = PaymentNotificationInvalidError()
    with pytest.raises(PaymentNotificationInvalidError):
        await ctx.service.handle_notification({})
    assert ctx.payments.mock_calls == ctx.orders.mock_calls == ctx.session.mock_calls == []


@pytest.fixture
def form_app(monkeypatch: pytest.MonkeyPatch) -> tuple[FastAPI, AsyncMock]:
    app, service = FastAPI(), AsyncMock(spec=PaymentService)
    register_exception_handlers(app)
    app.include_router(router, prefix=_BASE)

    async def payment_service() -> AsyncMock:
        return service

    async def redis() -> AsyncMock:
        return AsyncMock(spec=Redis)

    async def handle(raw: Mapping[str, str]) -> None:
        ECPayPaymentClient().parse_notification(raw)

    service.handle_notification.side_effect = handle
    app.dependency_overrides[get_payment_service] = payment_service
    app.dependency_overrides[get_redis] = redis
    monkeypatch.setattr("app.api.dependencies.guards.rate_limit.check_rate_limit", AsyncMock(spec=check_rate_limit))
    return app, service


async def test_form_given_signed_unknown_and_empty_fields_will_preserve_every_value_and_ack(
    form_app: tuple[FastAPI, AsyncMock],
) -> None:
    app, service = form_app
    payment = build_shop_payment(order_id=11, merchant_trade_no=f"{_NUMBER}01")
    fields = ECPayPaymentClient().sign_notification(
        _notification_fields(payment, "paid", None) | {"Unknown": "  未知欄位 ~  ", "EmptyExtra": ""}
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"{_BASE}/notify", data=fields, headers={"Origin": "https://ecpay.example"})
    assert (response.status_code, response.text) == (200, "1|OK")
    assert response.headers["content-type"].startswith("text/plain")
    service.handle_notification.assert_awaited_once_with(fields)


@pytest.mark.parametrize("case", ["count", "name", "value", "duplicate", "signature"])
async def test_form_given_invalid_raw_input_will_return_400(form_app: tuple[FastAPI, AsyncMock], case: str) -> None:
    from urllib.parse import urlencode

    app, _ = form_app
    payment = build_shop_payment(order_id=11, merchant_trade_no=f"{_NUMBER}01")
    fields = ECPayPaymentClient().sign_notification(_notification_fields(payment, "paid", None))
    extra = {f"Extra{index}": "" for index in range(51)} if case == "count" else {}
    if case == "name":
        extra = {"n" * 51: ""}
    if case == "value":
        extra = {"Extra": "v" * 501}
    if case == "signature":
        extra = {"CheckMacValue": "invalid"}
    body = urlencode(fields | extra) + ("&RtnMsg=duplicate" if case == "duplicate" else "")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            f"{_BASE}/notify", content=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
    assert (response.status_code, response.json()["code"]) == (400, "SHOP_PAYMENT_NOTIFICATION_INVALID")


@pytest.mark.parametrize(
    "trade_no", [f"{_NUMBER}01", None, "invalid", f" {_NUMBER}01", "XX20261113ABCDEFGH01", "x" * 256]
)
async def test_result_given_browser_form_will_redirect_without_cookie_or_service_call(
    form_app: tuple[FastAPI, AsyncMock], trade_no: str | None
) -> None:
    app, service = form_app
    fields = {"Untrusted": "ignored", "MerchantTradeNo": trade_no} if trade_no else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"{_BASE}/result", data=fields)
    expected = f"{str(settings.FRONTEND_URL).rstrip('/')}/shop/orders"
    if trade_no == f"{_NUMBER}01":
        expected += f"/{_NUMBER}?payment=returned"
    assert (response.status_code, response.headers["location"]) == (303, expected)
    service.handle_notification.assert_not_awaited()


async def test_form_given_exact_field_and_length_limits_will_preserve_fields_and_ack(
    form_app: tuple[FastAPI, AsyncMock],
) -> None:
    app, service = form_app
    payment = build_shop_payment(order_id=11, merchant_trade_no=f"{_NUMBER}01")
    raw = _notification_fields(payment, "paid", None)
    raw |= {f"Extra{index}": "" for index in range(31)} | {"n" * 50: "v" * 500}
    fields = ECPayPaymentClient().sign_notification(raw)
    assert len(fields) == 50
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"{_BASE}/notify", data=fields)
    assert (response.status_code, response.text) == (200, "1|OK")
    service.handle_notification.assert_awaited_once_with(fields)


@pytest.mark.parametrize("result", ["paid", "failed"])
def test_simulation_fields_given_payment_will_include_complete_spec_and_signed_amount(result: str) -> None:
    from typing import Literal, cast

    payment = build_shop_payment(order_id=11, merchant_trade_no=f"{_NUMBER}01", amount=280)
    fields = _notification_fields(payment, cast(Literal["paid", "failed"], result), 281)
    notification = ECPayPaymentClient().parse_notification(ECPayPaymentClient().sign_notification(fields))
    assert len(fields) == 17
    assert fields["SimulatePaid"] == "0" and fields["TradeAmt"] == "281"
    assert (notification.paid, notification.paid_at is not None) == (result == "paid", result == "paid")


async def test_simulation_given_production_will_refuse_before_database_or_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MODE", "production")
    with pytest.raises(BusinessError, match="production 禁止"):
        await simulate_payment(f"{_NUMBER}01", "paid", None)
