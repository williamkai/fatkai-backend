from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import settings
from app.features.shop.constants import PAYMENT_NOTIFY_PATH, PAYMENT_RESULT_PATH
from app.features.shop.models import Order, Payment
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.shared.constants import OrderStatus, PaymentStatus
from app.utils.date_utils import UTC_TZ, now_utc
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
_NOTIFY = f"{settings.API_V1_STR}{PAYMENT_NOTIFY_PATH}"
_RESULT = f"{settings.API_V1_STR}{PAYMENT_RESULT_PATH}"
_ORDERS = f"{settings.API_V1_STR}/shop/orders"
_NUMBER = "SH20261113ABCDEFGH"
_PAID_AT = datetime(2026, 11, 13, 6, 30, tzinfo=UTC_TZ)


@dataclass
class NotifyContext:
    headers: dict[str, str]
    number: str
    factory: ShopFactory


async def _context(
    client: AsyncClient, users: ApiUserFactory, sessions: AsyncSessionFactory, **overrides: Any
) -> NotifyContext:
    admin = await admin_headers(client)
    base = f"{settings.API_V1_STR}/admin/shop"
    category = data_of(await client.post(f"{base}/categories/", headers=admin, json={"name": "通知分類"}))
    product = data_of(
        await client.post(
            f"{base}/products/",
            headers=admin,
            json={"name": "通知商品", "category_id": category["id"], "variants": [{"name": "規格", "price": 100}]},
        )
    )
    user = await users.create()
    headers = auth_headers(await async_login(client, user))
    factory = ShopFactory(sessions)
    numbers = await factory.create_orders(
        user_id=user.user_id, variant_id=product["variants"][0]["id"], order_number=_NUMBER, **overrides
    )
    await factory.create_payments(numbers[0], [{"status": PaymentStatus.PENDING}])
    client.cookies.clear()
    return NotifyContext(headers, numbers[0], factory)


def _signed(
    number: str, *, attempt: int = 1, raw_fields: dict[str, str] | None = None, **overrides: str
) -> dict[str, str]:
    fields = {
        "MerchantID": settings.ecpay_payment_merchant_id or "",
        "MerchantTradeNo": f"{number}{attempt:02d}",
        "StoreID": "",
        "RtnCode": "1",
        "RtnMsg": "交易成功",
        "TradeNo": f"PROVIDER{attempt:02d}",
        "TradeAmt": "280",
        "PaymentDate": "2026/11/13 14:30:00",
        "PaymentType": "Credit_CreditCard",
        "PaymentTypeChargeFee": "6.0",
        "TradeDate": "2026/11/13 14:25:00",
        "PlatformID": "",
        "SimulatePaid": "0",
        "CustomField1": "",
        "CustomField2": "",
        "CustomField3": "",
        "CustomField4": "",
        **(raw_fields or {}),
        **overrides,
    }
    return ECPayPaymentClient().sign_notification(fields)


async def _snapshot(sessions: AsyncSessionFactory, number: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    async with sessions() as session:
        order = (await session.scalars(select(Order).where(Order.order_number == number))).one()
        payments = (
            await session.scalars(select(Payment).where(Payment.order_id == order.id).order_by(Payment.id))
        ).all()
        return (
            {column.name: getattr(order, column.name) for column in Order.__table__.columns},
            [
                {column.name: getattr(payment, column.name) for column in Payment.__table__.columns}
                for payment in payments
            ],
        )


def _assert_ack(response: Response) -> None:
    assert (response.status_code, response.text) == (200, "1|OK")
    assert response.headers["content-type"].startswith("text/plain")


async def test_notify_given_paid_form_without_cookie_will_persist_payment_and_expose_paid_order(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    fields = _signed(ctx.number, Unknown="  未知欄位 ~  ", EmptyExtra="")
    _assert_ack(await async_client.post(_NOTIFY, data=fields, headers={"Origin": "https://payment.ecpay.com.tw"}))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    payment = payments[0]
    assert (order["status"], payment["status"], payment["needs_refund"]) == ("paid", "succeeded", False)
    assert payment["provider_trade_no"] == fields["TradeNo"] and payment["paid_at"] == _PAID_AT
    assert payment["provider_payload"] == {name: value for name, value in fields.items() if name != "CheckMacValue"}
    detail = data_of(await async_client.get(f"{_ORDERS}/{ctx.number}", headers=ctx.headers))
    assert (detail["status"], detail["can_start_payment"], detail["latest_payment_status"]) == (
        "paid",
        False,
        "succeeded",
    )


@pytest.mark.parametrize("rtn_code", ["1", "10100001"])
async def test_notify_given_succeeded_payment_will_ack_repeat_or_failure_without_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    rtn_code: str,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number)))
    before = await _snapshot(transactional_session_factory, ctx.number)
    fields = _signed(ctx.number, RtnCode=rtn_code)
    _assert_ack(await async_client.post(_NOTIFY, data=fields))
    assert await _snapshot(transactional_session_factory, ctx.number) == before


@pytest.mark.parametrize("old_status", [PaymentStatus.SUPERSEDED, PaymentStatus.FAILED])
async def test_notify_given_old_payment_paid_will_pay_order_and_preserve_other_pending_payment(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    old_status: PaymentStatus,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    data_of(await async_client.post(f"{_ORDERS}/{ctx.number}/payments", headers=ctx.headers))
    if old_status == PaymentStatus.FAILED:
        _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number, RtnCode="10100001", PaymentDate="")))
    before = await _snapshot(transactional_session_factory, ctx.number)
    assert before[1][0]["status"] == old_status
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number)))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    assert (order["status"], payments[0]["status"], payments[0]["needs_refund"]) == ("paid", "succeeded", False)
    assert payments[1] == before[1][1]


async def test_notify_given_second_payment_after_order_paid_will_record_unapplied_payment(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    data_of(await async_client.post(f"{_ORDERS}/{ctx.number}/payments", headers=ctx.headers))
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number)))
    before = await _snapshot(transactional_session_factory, ctx.number)
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number, attempt=2)))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    assert order == before[0] and payments[0] == before[1][0]
    assert (payments[1]["status"], payments[1]["needs_refund"]) == ("succeeded", True)
    assert payments[1]["provider_trade_no"] == "PROVIDER02" and payments[1]["paid_at"] == _PAID_AT


@pytest.mark.parametrize("state", ["cancelled", "expired", "overdue"])
async def test_notify_given_final_or_overdue_order_will_record_unapplied_payment_without_reviving_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    state: str,
) -> None:
    overrides = {"payment_deadline": now_utc() - timedelta(seconds=1)} if state == "overdue" else {"status": state}
    ctx = await _context(async_client, api_user_factory, transactional_session_factory, **overrides)
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number)))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    assert order["status"] == (OrderStatus.EXPIRED if state == "overdue" else state)
    assert (payments[0]["status"], payments[0]["needs_refund"]) == ("succeeded", True)


async def test_notify_given_amount_mismatch_will_record_unapplied_payment_and_preserve_pending_order(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    before = await _snapshot(transactional_session_factory, ctx.number)
    _assert_ack(await async_client.post(_NOTIFY, data=_signed(ctx.number, TradeAmt="281")))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    assert order == before[0] and order["status"] == OrderStatus.PENDING_PAYMENT
    assert (payments[0]["status"], payments[0]["needs_refund"]) == ("succeeded", True)


async def test_notify_given_failed_payment_will_record_failure_and_allow_new_payment(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    fields = _signed(ctx.number, RtnCode="10100001", PaymentDate="")
    _assert_ack(await async_client.post(_NOTIFY, data=fields))
    order, payments = await _snapshot(transactional_session_factory, ctx.number)
    assert (order["status"], payments[0]["status"], payments[0]["paid_at"]) == ("pending_payment", "failed", None)
    assert payments[0]["provider_trade_no"] == fields["TradeNo"]
    assert payments[0]["provider_payload"] == {name: value for name, value in fields.items() if name != "CheckMacValue"}
    form = data_of(await async_client.post(f"{_ORDERS}/{ctx.number}/payments", headers=ctx.headers))
    assert form["fields"]["MerchantTradeNo"] == f"{ctx.number}02"
    assert [row["status"] for row in (await _snapshot(transactional_session_factory, ctx.number))[1]] == [
        "failed",
        "pending",
    ]


@pytest.mark.parametrize("case", ["signature", "merchant", "unknown", "count", "name", "value"])
async def test_notify_given_invalid_notification_will_return_400_and_change_no_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    case: str,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    before = await _snapshot(transactional_session_factory, ctx.number)
    invalid_fields: dict[str, dict[str, str]] = {
        "merchant": {"MerchantID": "9999999"},
        "unknown": {"MerchantTradeNo": "UNKNOWN01"},
        "count": {f"Extra{index}": "" for index in range(51)},
        "name": {"n" * 51: ""},
        "value": {"Extra": "v" * 501},
    }
    fields = _signed(ctx.number, raw_fields=invalid_fields.get(case, {}))
    if case == "signature":
        fields["CheckMacValue"] = "0" * 64
    response = await async_client.post(_NOTIFY, data=fields)
    assert (response.status_code, response.json()["code"]) == (400, "SHOP_PAYMENT_NOTIFICATION_INVALID")
    assert await _snapshot(transactional_session_factory, ctx.number) == before


async def test_notify_given_signed_extra_field_tampered_after_signing_will_reject_without_changes(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    before = await _snapshot(transactional_session_factory, ctx.number)
    fields = _signed(ctx.number, Extra="  原始值  ")
    fields["Extra"] = "原始值"
    response = await async_client.post(_NOTIFY, data=fields)
    assert response.status_code == 400
    assert await _snapshot(transactional_session_factory, ctx.number) == before


@pytest.mark.parametrize("production", [False, True])
async def test_notify_given_simulated_payment_will_apply_only_outside_production(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
    production: bool,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    fields = _signed(ctx.number, SimulatePaid="1")
    if production:
        await ctx.factory.update_order(ctx.number, payment_deadline=now_utc() - timedelta(seconds=1))
        # 三個值須先讀出：設定其中一項後，其餘兩項就不再回落到公開測試值。
        merchant_id = settings.ecpay_payment_merchant_id
        hash_key, hash_iv = settings.ecpay_payment_hash_key, settings.ecpay_payment_hash_iv
        monkeypatch.setattr(settings, "ECPAY_PAYMENT_MERCHANT_ID", merchant_id)
        monkeypatch.setattr(settings, "ECPAY_PAYMENT_HASH_KEY", SecretStr(hash_key or ""))
        monkeypatch.setattr(settings, "ECPAY_PAYMENT_HASH_IV", SecretStr(hash_iv or ""))
        monkeypatch.setattr(settings, "MODE", "production")
    before = await _snapshot(transactional_session_factory, ctx.number)
    _assert_ack(await async_client.post(_NOTIFY, data=fields))
    after = await _snapshot(transactional_session_factory, ctx.number)
    if production:
        assert after == before
    else:
        assert (after[0]["status"], after[1][0]["status"], after[1][0]["needs_refund"]) == ("paid", "succeeded", False)


@pytest.mark.parametrize(
    "trade_no", [f"{_NUMBER}01", None, "invalid", f" {_NUMBER}01", "XX20261113ABCDEFGH01", "x" * 256]
)
async def test_result_given_browser_without_cookie_will_redirect_and_change_no_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    trade_no: str | None,
) -> None:
    ctx = await _context(async_client, api_user_factory, transactional_session_factory)
    before = await _snapshot(transactional_session_factory, ctx.number)
    fields = {"RtnCode": "1", "CheckMacValue": "untrusted", "MerchantTradeNo": trade_no} if trade_no else {}
    response = await async_client.post(_RESULT, data=fields, headers={"Origin": "https://payment.ecpay.com.tw"})
    expected = f"{str(settings.FRONTEND_URL).rstrip('/')}/shop/orders"
    if trade_no == f"{_NUMBER}01":
        expected += f"/{_NUMBER}?payment=returned"
    assert (response.status_code, response.headers["location"]) == (303, expected)
    assert await _snapshot(transactional_session_factory, ctx.number) == before
