from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select

from app.core.config import settings
from app.database.postgres import engine
from app.features.shop.models import Order, Payment
from app.integrations.ecpay.signature import verify_check_mac_value
from app.shared.constants import OrderStatus, PaymentStatus
from app.utils.date_utils import now_utc
from tests.integration.api.nutrition_catalog_test_support import admin_headers, data_of
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, ShopFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]
_ORDERS = f"{settings.API_V1_STR}/shop/orders/"
_ADMIN = f"{settings.API_V1_STR}/admin/shop"
_FORM_FIELDS = {
    "MerchantID",
    "MerchantTradeNo",
    "MerchantTradeDate",
    "PaymentType",
    "TotalAmount",
    "TradeDesc",
    "ItemName",
    "ReturnURL",
    "OrderResultURL",
    "ChoosePayment",
    "EncryptType",
    "CheckMacValue",
}
_LIST_FIELDS = {
    "order_number",
    "status",
    "fulfilment_status",
    "total",
    "created_at",
    "payment_deadline",
    "item_count",
    "summary",
}


@dataclass
class PaymentContext:
    headers: dict[str, str]
    admin: dict[str, str]
    number: str
    factory: ShopFactory


async def _context(
    client: AsyncClient, users: ApiUserFactory, sessions: AsyncSessionFactory, **overrides: Any
) -> PaymentContext:
    admin = await admin_headers(client)
    category = data_of(await client.post(f"{_ADMIN}/categories/", headers=admin, json={"name": "付款分類"}))
    product = data_of(
        await client.post(
            f"{_ADMIN}/products/",
            headers=admin,
            json={"name": "付款商品", "category_id": category["id"], "variants": [{"name": "規格", "price": 100}]},
        )
    )
    user = await users.create()
    headers = auth_headers(await async_login(client, user))
    factory = ShopFactory(sessions)
    numbers = await factory.create_orders(user_id=user.user_id, variant_id=product["variants"][0]["id"], **overrides)
    return PaymentContext(headers, admin, numbers[0], factory)


async def _payments(sessions: AsyncSessionFactory, number: str) -> list[Payment]:
    async with sessions() as session:
        stmt = select(Payment).join(Order).where(Order.order_number == number).order_by(Payment.id)
        return list((await session.scalars(stmt)).all())


@pytest.fixture
def payment_selects() -> Iterator[list[str]]:
    statements: list[str] = []

    def record(*args: object) -> None:
        statement = str(args[2])
        if statement.lstrip().upper().startswith("SELECT") and "shop_payments" in statement:
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


async def test_start_payment_given_owned_order_will_return_signed_form_and_persist_one_pending(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    form = data_of(await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=ctx.headers))
    assert set(form) == {"action_url", "fields"} and form["action_url"] == str(settings.ECPAY_PAYMENT_URL)
    fields = form["fields"]
    assert set(fields) == _FORM_FIELDS
    assert fields["MerchantTradeNo"] == f"{ctx.number}01" and fields["TotalAmount"] == 280
    assert fields["MerchantID"] == settings.ecpay_payment_merchant_id
    assert fields["ItemName"] == f"訂單 {ctx.number}"
    base = f"{str(settings.SERVER.base_url).rstrip('/')}{settings.API_V1_STR}/shop/payments"
    assert fields["ReturnURL"] == f"{base}/notify" and fields["OrderResultURL"] == f"{base}/result"
    key, iv = settings.ecpay_payment_hash_key, settings.ecpay_payment_hash_iv
    assert key and iv
    assert verify_check_mac_value({name: str(value) for name, value in fields.items()}, hash_key=key, hash_iv=iv)
    payments = await _payments(transactional_session_factory, ctx.number)
    assert len(payments) == 1
    assert (payments[0].merchant_trade_no, payments[0].amount, payments[0].status) == (
        f"{ctx.number}01",
        280,
        PaymentStatus.PENDING,
    )


async def test_start_payment_given_second_attempt_will_supersede_first_and_keep_one_pending(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    url = f"{_ORDERS}{ctx.number}/payments"
    first = data_of(await async_client.post(url, headers=ctx.headers))
    second = data_of(await async_client.post(url, headers=ctx.headers))
    assert [first["fields"]["MerchantTradeNo"], second["fields"]["MerchantTradeNo"]] == [
        f"{ctx.number}01",
        f"{ctx.number}02",
    ]
    payments = await _payments(transactional_session_factory, ctx.number)
    assert [payment.status for payment in payments] == [PaymentStatus.SUPERSEDED, PaymentStatus.PENDING]
    assert all(payment.amount == 280 and payment.needs_refund is False for payment in payments)


async def test_start_payment_given_another_users_order_will_return_same_404_as_missing_order(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    other = auth_headers(await async_login(async_client, await api_user_factory.create()))
    foreign = await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=other)
    missing = await async_client.post(f"{_ORDERS}UNKNOWN/payments", headers=other)
    assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json()
    assert foreign.json()["message"] == "找不到該訂單"
    assert await _payments(transactional_session_factory, ctx.number) == []


async def test_start_payment_given_unauthenticated_request_will_reject(async_client: AsyncClient) -> None:
    async_client.cookies.clear()
    response = await async_client.post(f"{_ORDERS}UNKNOWN/payments")
    assert (response.status_code, response.json()["code"]) == (401, "AUTH_FAILED")


@pytest.mark.parametrize("status", [OrderStatus.CANCELLED, OrderStatus.PAID, OrderStatus.EXPIRED])
async def test_start_payment_given_final_order_will_return_409_without_payment(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    status: OrderStatus,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory, status=status)
    response = await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=ctx.headers)
    assert (response.status_code, response.json()["code"]) == (409, "SHOP_ORDER_STATE_CONFLICT")
    assert response.json()["data"] == {"status": status, "fulfilment_status": "unfulfilled"}
    assert await _payments(transactional_session_factory, ctx.number) == []


async def test_start_payment_given_overdue_order_will_persist_expiry_despite_conflict(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(
        async_client, api_user_factory, transactional_session_factory, payment_deadline=now_utc() - timedelta(seconds=1)
    )
    response = await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=ctx.headers)
    assert response.status_code == 409 and response.json()["data"]["status"] == "expired"
    async with transactional_session_factory() as session:
        assert await session.scalar(select(Order.status).where(Order.order_number == ctx.number)) == "expired"
    assert await _payments(transactional_session_factory, ctx.number) == []


async def test_order_detail_given_start_then_cancel_will_expose_payment_state_and_preserve_pending_payment(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    url = f"{_ORDERS}{ctx.number}"
    before = data_of(await async_client.get(url, headers=ctx.headers))
    assert before["can_start_payment"] is True and before["latest_payment_status"] is None
    data_of(await async_client.post(f"{url}/payments", headers=ctx.headers))
    after = data_of(await async_client.get(url, headers=ctx.headers))
    assert after["can_start_payment"] is True and after["latest_payment_status"] == "pending"
    cancelled = data_of(await async_client.post(f"{url}/cancel", headers=ctx.headers))
    assert cancelled["can_start_payment"] is False and cancelled["latest_payment_status"] == "pending"
    assert (await _payments(transactional_session_factory, ctx.number))[0].status == PaymentStatus.PENDING


async def test_order_detail_given_expiry_after_start_will_preserve_pending_payment(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    url = f"{_ORDERS}{ctx.number}"
    data_of(await async_client.post(f"{url}/payments", headers=ctx.headers))
    await ctx.factory.update_order(ctx.number, payment_deadline=now_utc() - timedelta(seconds=1))
    detail = data_of(await async_client.get(url, headers=ctx.headers))
    assert detail["status"] == "expired" and detail["can_start_payment"] is False
    assert detail["latest_payment_status"] == "pending"
    assert (await _payments(transactional_session_factory, ctx.number))[0].status == PaymentStatus.PENDING


async def test_admin_order_detail_given_payments_will_list_oldest_first_without_provider_payload(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory, status=OrderStatus.PAID)
    paid_at = now_utc() - timedelta(hours=1)
    await ctx.factory.create_payments(
        ctx.number,
        [
            {"status": PaymentStatus.FAILED, "created_at": paid_at + timedelta(minutes=1)},
            {
                "status": PaymentStatus.SUCCEEDED,
                "needs_refund": True,
                "paid_at": paid_at,
                "created_at": paid_at,
                "provider_trade_no": "PROVIDER001",
                "provider_payload": {"private": "資料"},
            },
        ],
    )
    detail = data_of(await async_client.get(f"{_ADMIN}/orders/{ctx.number}", headers=ctx.admin))
    assert detail["can_start_payment"] is False and detail["latest_payment_status"] == "failed"
    payments = detail["payments"]
    assert [row["merchant_trade_no"] for row in payments] == [f"{ctx.number}02", f"{ctx.number}01"]
    assert all(
        set(row)
        == {"merchant_trade_no", "provider_trade_no", "amount", "status", "needs_refund", "paid_at", "created_at"}
        for row in payments
    )
    assert (
        payments[0]["provider_trade_no"],
        payments[0]["amount"],
        payments[0]["status"],
        payments[0]["needs_refund"],
    ) == (
        "PROVIDER001",
        280,
        "succeeded",
        True,
    )
    assert payments[0]["paid_at"] is not None and payments[1]["paid_at"] is None


@pytest.mark.parametrize("attempts", [0, 99])
async def test_order_detail_given_payment_limit_will_match_start_payment_rejection(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    attempts: int,
) -> None:
    overrides = {"payment_deadline": now_utc() + timedelta(minutes=30)} if attempts == 0 else {}
    ctx = await _context(async_client, api_user_factory, transactional_session_factory, **overrides)
    await ctx.factory.create_payments(ctx.number, [{"status": PaymentStatus.SUPERSEDED} for _ in range(attempts)])
    detail = data_of(await async_client.get(f"{_ORDERS}{ctx.number}", headers=ctx.headers))
    assert detail["can_start_payment"] is False
    response = await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=ctx.headers)
    code = "SHOP_PAYMENT_WINDOW_CLOSED" if attempts == 0 else "SHOP_PAYMENT_ATTEMPTS_EXHAUSTED"
    assert (response.status_code, response.json()["code"]) == (409, code)
    assert len(await _payments(transactional_session_factory, ctx.number)) == attempts


async def test_order_lists_given_payments_will_keep_existing_fields_without_loading_payments(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    payment_selects: list[str],
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    data_of(await async_client.post(f"{_ORDERS}{ctx.number}/payments", headers=ctx.headers))
    payment_selects.clear()
    for path, headers, fields in (
        (_ORDERS, ctx.headers, _LIST_FIELDS),
        (f"{_ADMIN}/orders/", ctx.admin, _LIST_FIELDS | {"user_id"}),
    ):
        page = data_of(await async_client.get(path, headers=headers))
        assert page["total"] == 1 and set(page["items"][0]) == fields
        assert page["items"][0]["order_number"] == ctx.number and page["items"][0]["item_count"] == 2
    assert payment_selects == []


async def test_payment_rate_limit_given_changed_ip_will_share_user_budget_and_isolate_other_user(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    monkeypatch.setattr(settings.RATE_LIMIT, "shop_payment_start_times", 1)
    url = f"{_ORDERS}{ctx.number}/payments"
    data_of(await async_client.post(url, headers=ctx.headers))
    response = await async_client.post(url, headers=ctx.headers | {"CF-Connecting-IP": "198.51.100.2"})
    assert (response.status_code, response.json()["code"]) == (429, "RATE_LIMIT_EXCEEDED")
    other = auth_headers(await async_login(async_client, await api_user_factory.create()))
    assert (await async_client.post(url, headers=other)).status_code == 404


async def test_start_payment_given_shop_disabled_will_return_404(
    async_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await admin_headers(async_client)
    monkeypatch.setattr(settings, "SHOP_ENABLED", False)
    assert (await async_client.post(f"{_ORDERS}UNKNOWN/payments", headers=headers)).status_code == 404
