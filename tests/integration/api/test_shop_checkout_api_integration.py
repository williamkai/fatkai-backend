from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event, func, select

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.database.postgres import engine
from app.features.shop.models import Order
from app.features.shop.repositories.order_repo import OrderRepository
from app.features.shop.use_cases.checkout import CheckoutUseCase
from app.shared.constants import OrderStatus
from app.utils.date_utils import now_utc, today_tpe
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
_ROOT = f"{settings.API_V1_STR}/shop"
_ADMIN = f"{settings.API_V1_STR}/admin/shop"
_ORDERS = f"{_ROOT}/orders/"
_PREVIEW = f"{_ROOT}/checkout/preview"
_HOME = {
    "kind": "home_delivery",
    "recipient_name": "測試收件人",
    "recipient_phone": "0912345678",
    "postal_code": "100001",
    "city": "臺北市",
    "district": "中正區",
    "address_line": "測試路 1 號",
}
_STORE = {
    "kind": "store_pickup",
    "recipient_name": "超商收件人",
    "recipient_phone": "0987654321",
    "store_brand": "family_mart",
    "store_id": "00123",
    "store_name": "測試門市",
    "store_address": "門市路 1 號",
}


@pytest.fixture
def shop_writes() -> Iterator[list[str]]:
    writes: list[str] = []

    def record(*args: object) -> None:
        statement = str(args[2])
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE")) and "shop_" in statement:
            writes.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield writes
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


async def _context(client: AsyncClient, factory: ApiUserFactory) -> dict[str, Any]:
    admin = await admin_headers(client)
    category = data_of(await client.post(f"{_ADMIN}/categories/", headers=admin, json={"name": "結帳分類"}))
    product = data_of(
        await client.post(
            f"{_ADMIN}/products/",
            headers=admin,
            json={
                "name": "棒球帽",
                "category_id": category["id"],
                "is_listed": True,
                "variants": [{"name": "藍色", "price": 100}, {"name": "紅色", "price": 150}],
            },
        )
    )
    method = data_of(
        await client.post(
            f"{_ADMIN}/shipping-methods/",
            headers=admin,
            json={
                "name": "宅配",
                "kind": "home_delivery",
                "fee": 80,
            },
        )
    )
    user = await factory.create()
    headers = auth_headers(await async_login(client, user))
    address = data_of(await client.post(f"{_ROOT}/shipping-addresses/", headers=headers, json=_HOME))
    return {"admin": admin, "product": product, "method": method, "user": user, "headers": headers, "address": address}


def _payload(context: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return {
        "items": [{"variant_id": context["product"]["variants"][0]["id"], "quantity": 2}],
        "shipping_method_id": context["method"]["id"],
        "shipping_address_id": context["address"]["id"],
        "expected_total": 280,
        "buyer_note": "測試備註",
        **overrides,
    }


async def _create(client: AsyncClient, context: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return data_of(await client.post(_ORDERS, headers=context["headers"], json=_payload(context, **overrides)))


def _assert_recipient_copy(order: dict[str, Any], source: dict[str, str]) -> None:
    fields = (
        "recipient_name",
        "recipient_phone",
        "postal_code",
        "city",
        "district",
        "address_line",
        "store_brand",
        "store_id",
        "store_name",
        "store_address",
    )
    for field in fields:
        assert order[field] == source.get(field)


async def _factory_order(
    factory: AsyncSessionFactory,
    context: dict[str, Any],
    **overrides: Any,
) -> str:
    return (
        await ShopFactory(factory).create_orders(
            user_id=context["user"].user_id,
            variant_id=context["product"]["variants"][0]["id"],
            **overrides,
        )
    )[0]


@pytest.mark.parametrize("threshold,expected_fee", [(201, 80), (200, 0), (0, 0), (None, 80)])
async def test_checkout_preview_given_threshold_will_calculate_boundary_without_writing(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
    threshold: int | None,
    expected_fee: int,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    await async_client.patch(
        f"{_ADMIN}/shipping-methods/{ctx['method']['id']}",
        headers=ctx["admin"],
        json={"free_shipping_threshold": threshold},
    )
    body = {key: value for key, value in _payload(ctx).items() if key in {"items", "shipping_method_id"}}
    shop_writes.clear()
    preview = data_of(await async_client.post(_PREVIEW, headers=ctx["headers"], json=body))
    assert (preview["subtotal"], preview["shipping_fee"], preview["total"]) == (200, expected_fee, 200 + expected_fee)
    assert preview["lines"] == [
        {
            "product_id": ctx["product"]["id"],
            "product_name": "棒球帽",
            "variant_id": body["items"][0]["variant_id"],
            "variant_name": "藍色",
            "unit_price": 100,
            "quantity": 2,
            "line_total": 200,
            "cover_image_url": None,
        }
    ]
    assert shop_writes == []


async def test_checkout_preview_given_no_method_will_leave_fee_and_total_null(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    result = data_of(await async_client.post(_PREVIEW, headers=ctx["headers"], json={"items": _payload(ctx)["items"]}))
    assert (result["subtotal"], result["shipping_fee"], result["total"]) == (200, None, None)


@pytest.mark.parametrize("pickup", [False, True])
async def test_checkout_given_matching_shipping_will_copy_every_field_and_generate_unique_order_numbers(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    pickup: bool,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    source = _HOME
    if pickup:
        source = _STORE
        ctx["address"] = data_of(
            await async_client.post(f"{_ROOT}/shipping-addresses/", headers=ctx["headers"], json=source)
        )
        ctx["method"] = data_of(
            await async_client.post(
                f"{_ADMIN}/shipping-methods/",
                headers=ctx["admin"],
                json={
                    "name": "全家取貨",
                    "kind": "store_pickup",
                    "store_brand": "family_mart",
                    "fee": 80,
                },
            )
        )
    first, second = await _create(async_client, ctx), await _create(async_client, ctx)
    assert first["order_number"] != second["order_number"]
    assert re.fullmatch(rf"SH{today_tpe():%Y%m%d}[2-9A-HJ-NP-Z]{{8}}", first["order_number"])
    assert (first["status"], first["fulfilment_status"]) == ("pending_payment", "unfulfilled")
    assert (first["subtotal"], first["shipping_fee"], first["total"], first["buyer_note"]) == (200, 80, 280, "測試備註")
    assert first["shipping_method_name"] == ctx["method"]["name"] and first["shipping_kind"] == source["kind"]
    _assert_recipient_copy(first, source)
    assert first["tracking_number"] is None and first["shipped_at"] is None
    assert first["can_start_payment"] is True and first["latest_payment_status"] is None
    line = first["lines"][0]
    assert (line["product_name"], line["variant_name"], line["unit_price"], line["quantity"], line["line_total"]) == (
        "棒球帽",
        "藍色",
        100,
        2,
        200,
    )
    assert line["variant_id"] == ctx["product"]["variants"][0]["id"]
    deadline = datetime.fromisoformat(first["payment_deadline"])
    assert timedelta(hours=23, minutes=59) < deadline - now_utc() <= timedelta(hours=24)


async def test_checkout_given_wrong_total_will_report_fresh_amounts_before_any_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
) -> None:
    ctx = await _context(async_client, api_user_factory)
    shop_writes.clear()
    response = await async_client.post(_ORDERS, headers=ctx["headers"], json=_payload(ctx, expected_total=1))
    assert (response.status_code, response.json()["code"]) == (409, "SHOP_TOTAL_MISMATCH")
    assert response.json()["data"] == {"subtotal": 200, "shipping_fee": 80, "total": 280}
    assert shop_writes == []


@pytest.mark.parametrize(
    "change",
    ["variant_unlisted", "variant_deleted", "product_unlisted", "product_deleted", "category_inactive", "unknown"],
)
async def test_checkout_variants_given_unpurchasable_or_unknown_will_report_ids_and_names_without_partial_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
    change: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    product = ctx["product"]
    variant_id = product["variants"][0]["id"]
    if change.startswith("variant"):
        variants = [
            {"id": row["id"], "name": row["name"], "price": row["price"], "is_listed": False}
            for row in product["variants"]
        ]
        await async_client.patch(
            f"{_ADMIN}/products/{product['id']}",
            headers=ctx["admin"],
            json={"variants": variants if change == "variant_unlisted" else variants[1:]},
        )
    elif change.startswith("product"):
        method = "DELETE" if change == "product_deleted" else "PATCH"
        await async_client.request(
            method, f"{_ADMIN}/products/{product['id']}", headers=ctx["admin"], json={"is_listed": False}
        )
    elif change == "category_inactive":
        await async_client.patch(
            f"{_ADMIN}/categories/{product['category_id']}", headers=ctx["admin"], json={"is_active": False}
        )
    else:
        variant_id = 2147483647
    items = [{"variant_id": variant_id, "quantity": 2}, {"variant_id": product["variants"][1]["id"], "quantity": 1}]
    shop_writes.clear()
    for path, body in ((_PREVIEW, {"items": items}), (_ORDERS, _payload(ctx, items=items))):
        response = await async_client.post(path, headers=ctx["headers"], json=body)
        assert (response.status_code, response.json()["code"]) == (409, "SHOP_VARIANTS_UNPURCHASABLE")
        failed = response.json()["data"]["variants"][0]
        assert failed == {
            "variant_id": variant_id,
            "product_name": None if change == "unknown" else "棒球帽",
            "variant_name": None if change == "unknown" else "藍色",
        }
    assert shop_writes == []


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"variant_id": 1, "quantity": 0}],
        [{"variant_id": 1, "quantity": 100}],
        [{"variant_id": 1, "quantity": 1.5}],
        [{"variant_id": 1, "quantity": 1}] * 2,
        [{"variant_id": n + 1, "quantity": 1} for n in range(51)],
    ],
)
async def test_checkout_items_given_invalid_bounds_or_duplicates_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    items: list[dict[str, Any]],
) -> None:
    ctx = await _context(async_client, api_user_factory)
    for path, body in ((_PREVIEW, {"items": items}), (_ORDERS, _payload(ctx, items=items))):
        assert (await async_client.post(path, headers=ctx["headers"], json=body)).status_code == 422


@pytest.mark.parametrize("state", ["inactive", "deleted", "missing"])
async def test_checkout_given_unavailable_shipping_method_will_return_not_found_before_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
    state: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    url = f"{_ADMIN}/shipping-methods/{ctx['method']['id']}"
    if state == "inactive":
        await async_client.patch(url, headers=ctx["admin"], json={"is_active": False})
    elif state == "deleted":
        await async_client.delete(url, headers=ctx["admin"])
    else:
        ctx["method"]["id"] = 2147483647
    shop_writes.clear()
    response = await async_client.post(_ORDERS, headers=ctx["headers"], json=_payload(ctx))
    assert (response.status_code, response.json()["code"]) == (404, "RES_NOT_FOUND")
    assert shop_writes == []


@pytest.mark.parametrize("case", ["other", "deleted", "missing", "kind", "brand"])
async def test_checkout_given_invalid_shipping_address_will_reject_before_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
    case: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    if case == "other":
        ctx["headers"] = auth_headers(await async_login(async_client, await api_user_factory.create()))
    elif case == "deleted":
        await async_client.delete(f"{_ROOT}/shipping-addresses/{ctx['address']['id']}", headers=ctx["headers"])
    elif case == "missing":
        ctx["address"]["id"] = 2147483647
    else:
        ctx["address"] = data_of(
            await async_client.post(f"{_ROOT}/shipping-addresses/", headers=ctx["headers"], json=_STORE)
        )
        if case == "brand":
            ctx["method"] = data_of(
                await async_client.post(
                    f"{_ADMIN}/shipping-methods/",
                    headers=ctx["admin"],
                    json={"name": "7-ELEVEN", "kind": "store_pickup", "store_brand": "seven_eleven", "fee": 80},
                )
            )
    shop_writes.clear()
    response = await async_client.post(_ORDERS, headers=ctx["headers"], json=_payload(ctx))
    expected = (400, "SHOP_SHIPPING_MISMATCH") if case in {"kind", "brand"} else (404, "RES_NOT_FOUND")
    assert (response.status_code, response.json()["code"]) == expected
    assert shop_writes == []


async def test_order_copies_given_source_rename_reprice_method_and_address_edits_will_remain_unchanged(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    order = await _create(async_client, ctx)
    variants = [{"id": row["id"], "name": f"新{row['name']}", "price": 999} for row in ctx["product"]["variants"]]
    await async_client.patch(
        f"{_ADMIN}/products/{ctx['product']['id']}", headers=ctx["admin"], json={"name": "新商品", "variants": variants}
    )
    await async_client.patch(
        f"{_ADMIN}/shipping-methods/{ctx['method']['id']}", headers=ctx["admin"], json={"name": "新方法", "fee": 999}
    )
    url = f"{_ROOT}/shipping-addresses/{ctx['address']['id']}"
    await async_client.patch(url, headers=ctx["headers"], json={"recipient_name": "新名字", "address_line": "新地址"})
    await async_client.delete(url, headers=ctx["headers"])
    assert data_of(await async_client.get(f"{_ORDERS}{order['order_number']}", headers=ctx["headers"])) == order


async def test_order_number_given_unique_collision_will_retry_savepoint_and_create_one_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    first = await _create(async_client, ctx)
    numbers = iter([first["order_number"], f"SH{today_tpe():%Y%m%d}{'A' * 20}"])
    monkeypatch.setattr(CheckoutUseCase, "_new_number", staticmethod(lambda: next(numbers)))
    second = await _create(async_client, ctx)
    assert second["order_number"] != first["order_number"]
    async with transactional_session_factory() as session:
        assert (await session.scalar(select(func.count()).select_from(Order))) == 2


async def test_order_number_given_repeated_collisions_will_fail_without_partial_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    first = await _create(async_client, ctx)
    monkeypatch.setattr(CheckoutUseCase, "_new_number", staticmethod(lambda: first["order_number"]))
    response = await async_client.post(_ORDERS, headers=ctx["headers"], json=_payload(ctx))
    assert (response.status_code, response.json()["code"]) == (503, "SHOP_ORDER_NUMBER_UNAVAILABLE")
    async with transactional_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 1


async def test_checkout_given_line_write_failure_will_roll_back_header_with_entire_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async def fail_lines(self: OrderRepository, order_id: int, lines: list[dict[str, Any]]) -> None:
        raise DatabaseError()

    ctx = await _context(async_client, api_user_factory)
    monkeypatch.setattr(OrderRepository, "create_lines", fail_lines)
    response = await async_client.post(_ORDERS, headers=ctx["headers"], json=_payload(ctx))
    assert (response.status_code, response.json()["code"]) == (500, "DB_ERROR")
    async with transactional_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 0


async def test_checkout_given_storage_amount_overflow_will_return_typed_error_before_write(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    shop_writes: list[str],
) -> None:
    ctx = await _context(async_client, api_user_factory)
    product = data_of(
        await async_client.patch(
            f"{_ADMIN}/products/{ctx['product']['id']}",
            headers=ctx["admin"],
            json={"variants": [{"name": str(index), "price": 9999999} for index in range(3)]},
        )
    )
    items = [{"variant_id": variant["id"], "quantity": 99} for variant in product["variants"]]
    shop_writes.clear()
    for path, payload in ((_PREVIEW, {"items": items}), (_ORDERS, _payload(ctx, items=items))):
        response = await async_client.post(path, headers=ctx["headers"], json=payload)
        assert (response.status_code, response.json()["code"]) == (400, "SHOP_ORDER_AMOUNT_LIMIT")
    assert shop_writes == []


async def test_checkout_given_multiple_lines_will_sum_integer_prices_and_preserve_request_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    variants = ctx["product"]["variants"]
    items = [{"variant_id": variants[1]["id"], "quantity": 3}, {"variant_id": variants[0]["id"], "quantity": 2}]
    order = await _create(async_client, ctx, items=items, expected_total=730, buyer_note="")
    assert (order["subtotal"], order["shipping_fee"], order["total"]) == (650, 80, 730)
    assert [(line["variant_id"], line["line_total"]) for line in order["lines"]] == [
        (items[0]["variant_id"], 450),
        (items[1]["variant_id"], 200),
    ]


async def test_my_orders_given_pagination_status_and_other_user_will_scope_rows_and_detail_and_cancel(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    factory = ShopFactory(transactional_session_factory)
    numbers = await factory.create_orders(
        user_id=ctx["user"].user_id, variant_id=ctx["product"]["variants"][0]["id"], count=21
    )
    page = data_of(await async_client.get(_ORDERS, headers=ctx["headers"]))
    assert (page["total"], page["per_page"], page["total_pages"], len(page["items"])) == (21, 20, 2, 20)
    assert [row["order_number"] for row in page["items"]] == list(reversed(numbers))[:20]
    assert page["items"][0]["item_count"] == 2 and page["items"][0]["summary"] == "商品副本"
    assert (
        data_of(await async_client.get(_ORDERS, headers=ctx["headers"], params={"page": 2}))["items"][0]["order_number"]
        == numbers[0]
    )
    assert (await async_client.get(_ORDERS, headers=ctx["headers"], params={"per_page": 101})).status_code == 422
    await async_client.post(f"{_ORDERS}{numbers[0]}/cancel", headers=ctx["headers"])
    filtered = data_of(await async_client.get(_ORDERS, headers=ctx["headers"], params={"status": "cancelled"}))
    assert filtered["total"] == 1 and filtered["items"][0]["order_number"] == numbers[0]
    other = auth_headers(await async_login(async_client, await api_user_factory.create()))
    assert data_of(await async_client.get(_ORDERS, headers=other))["total"] == 0
    for method, suffix in (("GET", ""), ("POST", "/cancel")):
        foreign = await async_client.request(method, f"{_ORDERS}{numbers[1]}{suffix}", headers=other)
        missing = await async_client.request(method, f"{_ORDERS}UNKNOWN{suffix}", headers=other)
        assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json()


@pytest.mark.parametrize("action", ["detail", "list", "cancel", "admin_detail", "admin_list", "ship"])
async def test_order_expiry_given_overdue_pending_will_persist_expired_for_reads_lists_and_rejected_actions(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    action: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    number = await _factory_order(transactional_session_factory, ctx, payment_deadline=now_utc() - timedelta(seconds=1))
    if action in {"list", "admin_list"}:
        path, headers = (_ORDERS, ctx["headers"]) if action == "list" else (f"{_ADMIN}/orders/", ctx["admin"])
        pending = data_of(await async_client.get(path, headers=headers, params={"status": "pending_payment"}))
        expired = data_of(await async_client.get(path, headers=headers, params={"status": "expired"}))
        assert pending["total"] == 0 and expired["total"] == 1
    elif action in {"cancel", "ship"}:
        path, headers = (
            (f"{_ORDERS}{number}/cancel", ctx["headers"])
            if action == "cancel"
            else (f"{_ADMIN}/orders/{number}/ship", ctx["admin"])
        )
        response = await async_client.post(path, headers=headers, json={"tracking_number": "TRACK001"})
        assert response.status_code == 409 and response.json()["data"]["status"] == "expired"
    else:
        path, headers = (
            (f"{_ORDERS}{number}", ctx["headers"])
            if action == "detail"
            else (f"{_ADMIN}/orders/{number}", ctx["admin"])
        )
        assert data_of(await async_client.get(path, headers=headers))["status"] == "expired"
    async with transactional_session_factory() as session:
        assert await session.scalar(select(Order.status).where(Order.order_number == number)) == "expired"


@pytest.mark.parametrize("status", ["pending_payment", "paid", "cancelled", "expired"])
async def test_order_cancel_given_status_will_only_cancel_pending_and_preserve_final_states(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    status: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    number = await _factory_order(transactional_session_factory, ctx, status=status)
    response = await async_client.post(f"{_ORDERS}{number}/cancel", headers=ctx["headers"])
    if status == "pending_payment":
        assert data_of(response)["status"] == "cancelled"
        assert (await async_client.post(f"{_ORDERS}{number}/cancel", headers=ctx["headers"])).status_code == 409
    else:
        assert (response.status_code, response.json()["code"]) == (409, "SHOP_ORDER_STATE_CONFLICT")
        assert data_of(await async_client.get(f"{_ORDERS}{number}", headers=ctx["headers"]))["status"] == status


async def test_admin_orders_given_filters_will_include_user_id_and_match_status_fulfilment_and_number_prefix(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    number = await _factory_order(
        transactional_session_factory, ctx, status="paid", fulfilment_status="shipped", tracking_number="OLD"
    )
    await _factory_order(transactional_session_factory, ctx)
    query = {"status": "paid", "fulfilment_status": "shipped", "order_number": number[:-2]}
    result = data_of(await async_client.get(f"{_ADMIN}/orders/", headers=ctx["admin"], params=query))
    assert result["total"] == 1 and result["items"][0]["user_id"] == ctx["user"].user_id
    assert result["items"][0]["order_number"] == number
    assert (
        data_of(await async_client.get(f"{_ADMIN}/orders/", headers=ctx["admin"], params={"order_number": number}))[
            "total"
        ]
        == 1
    )
    detail = data_of(await async_client.get(f"{_ADMIN}/orders/{number}", headers=ctx["admin"]))
    assert detail["user_id"] == ctx["user"].user_id


async def test_admin_fulfilment_given_paid_order_will_ship_then_complete_without_changing_payment_status(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    number = await _factory_order(transactional_session_factory, ctx, status=OrderStatus.PAID)
    url = f"{_ADMIN}/orders/{number}"
    assert (await async_client.post(f"{url}/complete", headers=ctx["admin"])).status_code == 409
    shipped = data_of(
        await async_client.post(f"{url}/ship", headers=ctx["admin"], json={"tracking_number": "TRACK001"})
    )
    assert (shipped["status"], shipped["fulfilment_status"], shipped["tracking_number"]) == (
        "paid",
        "shipped",
        "TRACK001",
    )
    assert shipped["shipped_at"] is not None
    assert (
        await async_client.post(f"{url}/ship", headers=ctx["admin"], json={"tracking_number": "OTHER"})
    ).status_code == 409
    completed = data_of(await async_client.post(f"{url}/complete", headers=ctx["admin"]))
    assert (completed["status"], completed["fulfilment_status"]) == ("paid", "completed")
    assert completed["shipped_at"] == shipped["shipped_at"] and completed["tracking_number"] == "TRACK001"
    assert (await async_client.post(f"{url}/complete", headers=ctx["admin"])).status_code == 409


@pytest.mark.parametrize("status", ["pending_payment", "cancelled", "expired"])
async def test_admin_ship_given_unpaid_order_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    status: str,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    number = await _factory_order(transactional_session_factory, ctx, status=status)
    response = await async_client.post(
        f"{_ADMIN}/orders/{number}/ship", headers=ctx["admin"], json={"tracking_number": "T001"}
    )
    assert (response.status_code, response.json()["code"]) == (409, "SHOP_ORDER_STATE_CONFLICT")


@pytest.mark.parametrize("tracking", ["", " ", "X" * 101])
async def test_admin_ship_given_invalid_tracking_number_will_return_422(
    async_client: AsyncClient, tracking: str
) -> None:
    response = await async_client.post(
        f"{_ADMIN}/orders/UNKNOWN/ship", headers=await admin_headers(async_client), json={"tracking_number": tracking}
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", f"{_ADMIN}/orders/"),
        ("GET", f"{_ADMIN}/orders/UNKNOWN"),
        ("POST", f"{_ADMIN}/orders/UNKNOWN/ship"),
        ("POST", f"{_ADMIN}/orders/UNKNOWN/complete"),
    ],
)
async def test_admin_order_routes_given_regular_user_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    method: str,
    path: str,
) -> None:
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    assert (await async_client.request(method, path, headers=headers, json={})).status_code == 403


async def test_order_creation_rate_limit_given_same_user_with_changed_ip_will_share_budget_and_isolate_other_user(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _context(async_client, api_user_factory)
    monkeypatch.setattr(settings.RATE_LIMIT, "shop_order_create_times", 1)
    await _create(async_client, ctx)
    response = await async_client.post(
        _ORDERS, headers=ctx["headers"] | {"CF-Connecting-IP": "198.51.100.2"}, json=_payload(ctx)
    )
    assert (response.status_code, response.json()["code"]) == (429, "RATE_LIMIT_EXCEEDED")
    other = auth_headers(await async_login(async_client, await api_user_factory.create()))
    # 新 User 的請求能進入配送驗證，證明沒有共用其他 User 的額度。
    assert (await async_client.post(_ORDERS, headers=other, json=_payload(ctx))).status_code == 404


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", _PREVIEW),
        ("POST", _ORDERS),
        ("GET", _ORDERS),
        ("GET", f"{_ORDERS}UNKNOWN"),
        ("POST", f"{_ORDERS}UNKNOWN/cancel"),
        ("GET", f"{_ADMIN}/orders/"),
        ("GET", f"{_ADMIN}/orders/UNKNOWN"),
        ("POST", f"{_ADMIN}/orders/UNKNOWN/ship"),
        ("POST", f"{_ADMIN}/orders/UNKNOWN/complete"),
    ],
)
async def test_part_b_routes_given_shop_disabled_will_return_404(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    headers = await admin_headers(async_client)
    monkeypatch.setattr(settings, "SHOP_ENABLED", False)
    assert (await async_client.request(method, path, headers=headers, json={})).status_code == 404
