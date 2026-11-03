"""後臺訂購餐次 API（issue #18 第 4 節）；401／403 由既有 route auth matrix 涵蓋。"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.features.restaurant.models import MealSession
from app.shared.constants import CartStatus, MealSessionStatus, MealType
from app.utils.date_utils import TPE_TZ, UTC_TZ, now_utc, today_tpe
from tests.integration.api.restaurant_cart_test_support import CartSetup
from tests.integration.api.restaurant_cart_test_support import (
    cart_setup as cart_setup,  # noqa: PLC0414
)
from tests.integration.api.restaurant_test_support import (
    ADMIN_MEAL_SESSIONS,
    admin_headers,
    create_meal_session,
    create_menu_item,
    data_of,
    meal_session_payload,
)
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import MealSessionFactory, MealSessionItemFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_NOT_FOUND_MESSAGE = "訂購餐次不存在或已刪除"
_SLOT_TAKEN_MESSAGE = "這個供餐日已有相同餐別的訂購餐次"
_TIME_FIELDS = ("order_cutoff_at", "pickup_start_at", "pickup_end_at")
_REQUIRED_FIELDS = ("service_date", "meal_type", *_TIME_FIELDS)
_ACTION_MESSAGES = {
    "publish": "只有草稿或已收單的訂購餐次可以發布",
    "close": "只有已發布的訂購餐次可以收單",
    "cancel": "只有已發布或已收單的訂購餐次可以取消；草稿請直接刪除",
    "delete": "只能刪除草稿；已發布過的訂購餐次請改為取消",
}


def _assert_error(response: Response, status_code: int, message: str) -> None:
    assert response.status_code == status_code, response.text
    code = {400: "BIZ_RULE_VIOLATION", 404: "RES_NOT_FOUND", 409: "RES_CONFLICT"}[status_code]
    assert (response.json()["code"], response.json()["message"]) == (code, message)


def _shift_times(payload: dict[str, Any], offsets: dict[str, int]) -> dict[str, Any]:
    """只平移指定時間（分鐘），其他欄位維持不變。"""
    return payload | {
        field: (datetime.fromisoformat(payload[field]) + timedelta(minutes=minutes)).isoformat()
        for field, minutes in offsets.items()
    }


async def _action(client: AsyncClient, headers: dict[str, str], meal_session_id: int, action: str) -> Response:
    url = f"{ADMIN_MEAL_SESSIONS}{meal_session_id}"
    if action == "get":
        return await client.get(url, headers=headers)
    if action == "patch":
        return await client.patch(url, headers=headers, json={"meal_type": "dinner"})
    if action == "delete":
        return await client.delete(url, headers=headers)
    return await client.post(f"{url}/{action}", headers=headers)


@pytest.mark.parametrize("use_utc_milliseconds", [False, True])
async def test_create_meal_session_given_valid_payload_will_return_draft_session(
    async_client: AsyncClient, use_utc_milliseconds: bool
) -> None:
    headers = await admin_headers(async_client)
    payload = meal_session_payload()
    if use_utc_milliseconds:
        payload |= {
            field: datetime.fromisoformat(payload[field])
            .astimezone(UTC_TZ)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
            for field in _TIME_FIELDS
        }

    created = data_of(await async_client.post(ADMIN_MEAL_SESSIONS, headers=headers, json=payload))

    assert (created["status"], created["is_accepting_orders"]) == ("draft", False)
    assert (created["service_date"], created["meal_type"]) == (payload["service_date"], "lunch")
    for field in _TIME_FIELDS:
        assert created[field].endswith("Z")
        assert datetime.fromisoformat(created[field]) == datetime.fromisoformat(payload[field])
    assert {"id", "created_at", "updated_at"} <= created.keys()
    assert created["created_at"].endswith("Z") and created["updated_at"].endswith("Z")


@pytest.mark.parametrize(
    "field,value",
    [
        *((field, None) for field in _REQUIRED_FIELDS),
        ("meal_type", "brunch"),
        *((field, "2030-01-03T10:30:00") for field in _TIME_FIELDS),
        ("service_date", "1999-12-31"),
        ("service_date", "2101-01-01"),
    ],
)
async def test_create_meal_session_given_invalid_field_will_return_422(
    async_client: AsyncClient, field: str, value: Any
) -> None:
    headers = await admin_headers(async_client)
    payload = meal_session_payload()
    if value is None:
        payload.pop(field)
    else:
        payload[field] = value

    response = await async_client.post(ADMIN_MEAL_SESSIONS, headers=headers, json=payload)

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "offsets,message",
    [
        ({"order_cutoff_at": 120}, "收單截止不能晚於取餐開始時間"),
        ({"pickup_end_at": -120}, "取餐結束時間必須晚於取餐開始時間"),
        ({"pickup_end_at": -180}, "取餐結束時間必須晚於取餐開始時間"),
        ({"pickup_start_at": -1440, "order_cutoff_at": -2880}, "取餐時間必須在供餐日當天（台北時間）"),
        ({"pickup_end_at": 1440}, "取餐時間必須在供餐日當天（台北時間）"),
        ({"order_cutoff_at": -10080}, "收單截止必須晚於現在"),
    ],
)
async def test_create_meal_session_given_time_rule_violation_will_return_400(
    async_client: AsyncClient, offsets: dict[str, int], message: str
) -> None:
    headers = await admin_headers(async_client)
    payload = _shift_times(meal_session_payload(), offsets)

    response = await async_client.post(ADMIN_MEAL_SESSIONS, headers=headers, json=payload)

    _assert_error(response, 400, message)


@pytest.mark.parametrize(
    "status,deleted,expected_status",
    [
        (MealSessionStatus.DRAFT, False, 409),
        (MealSessionStatus.PUBLISHED, False, 409),
        (MealSessionStatus.CLOSED, False, 409),
        (MealSessionStatus.CANCELLED, False, 200),
        (MealSessionStatus.DRAFT, True, 200),
    ],
)
async def test_create_meal_session_given_occupied_slot_will_return_409(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    status: MealSessionStatus,
    deleted: bool,
    expected_status: int,
) -> None:
    headers = await admin_headers(async_client)
    existing_id = await meal_session_factory.create(status=status, deleted_at=now_utc() if deleted else None)

    response = await async_client.post(ADMIN_MEAL_SESSIONS, headers=headers, json=meal_session_payload())

    if expected_status == 409:
        _assert_error(response, 409, _SLOT_TAKEN_MESSAGE)
    else:
        assert data_of(response)["id"] != existing_id


async def test_list_meal_sessions_given_filters_will_exclude_deleted_sessions(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory
) -> None:
    headers = await admin_headers(async_client)
    day = today_tpe() + timedelta(days=3)
    draft = await meal_session_factory.create(service_date=day)
    published = await meal_session_factory.create(
        service_date=day, meal_type=MealType.DINNER, status=MealSessionStatus.PUBLISHED
    )
    closed = await meal_session_factory.create(service_date=day + timedelta(days=1), status=MealSessionStatus.CLOSED)
    cancelled = await meal_session_factory.create(
        service_date=day + timedelta(days=2), status=MealSessionStatus.CANCELLED
    )
    await meal_session_factory.create(service_date=day, meal_type=MealType.SNACK, deleted_at=now_utc())

    async def listed_ids(**params: str) -> set[int]:
        page = data_of(await async_client.get(ADMIN_MEAL_SESSIONS, headers=headers, params=params))
        return {item["id"] for item in page["items"]}

    assert await listed_ids() == {draft, published, closed, cancelled}
    assert await listed_ids(start_date=day.isoformat(), end_date=day.isoformat()) == {draft, published}
    assert await listed_ids(start_date=(day + timedelta(days=1)).isoformat()) == {closed, cancelled}
    assert await listed_ids(end_date=(day + timedelta(days=1)).isoformat()) == {draft, published, closed}
    assert await listed_ids(status="cancelled") == {cancelled}
    assert await listed_ids(meal_type="lunch") == {draft, closed, cancelled}
    assert await listed_ids(
        start_date=day.isoformat(), end_date=day.isoformat(), status="published", meal_type="dinner"
    ) == {published}


@pytest.mark.parametrize("same_pickup_start", [False, True])
async def test_list_meal_sessions_given_order_and_page_size_will_paginate_in_order(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, same_pickup_start: bool
) -> None:
    headers = await admin_headers(async_client)
    day = today_tpe() + timedelta(days=3)
    third = await meal_session_factory.create(service_date=day + timedelta(days=1))
    first = await meal_session_factory.create(service_date=day)
    second = await meal_session_factory.create(
        service_date=day,
        meal_type=MealType.DINNER,
        pickup_start_at=datetime.combine(day, time(11, 30) if same_pickup_start else time(12), tzinfo=TPE_TZ),
    )
    params = {"order": "asc", "per_page": "2"}

    page1 = data_of(await async_client.get(ADMIN_MEAL_SESSIONS, headers=headers, params=params))
    page2 = data_of(await async_client.get(ADMIN_MEAL_SESSIONS, headers=headers, params=params | {"page": "2"}))
    descending = data_of(await async_client.get(ADMIN_MEAL_SESSIONS, headers=headers, params={"order": "desc"}))
    invalid = await async_client.get(
        ADMIN_MEAL_SESSIONS,
        headers=headers,
        params={"start_date": day.isoformat(), "end_date": (day - timedelta(days=1)).isoformat()},
    )

    assert [item["id"] for item in page1["items"]] == [first, second]
    assert [item["id"] for item in page2["items"]] == [third]
    assert (page1["total"], page1["total_pages"], page1["page"], page1["per_page"]) == (3, 2, 1, 2)
    assert [item["id"] for item in descending["items"]] == [third, second, first]
    assert invalid.status_code == 422, invalid.text


@pytest.mark.parametrize(
    "offsets,message",
    [
        ({"order_cutoff_at": 120}, "收單截止不能晚於取餐開始時間"),
        ({"pickup_end_at": -180}, "取餐結束時間必須晚於取餐開始時間"),
        ({"pickup_end_at": 1440}, "取餐時間必須在供餐日當天（台北時間）"),
        ({"order_cutoff_at": -10080}, "收單截止必須晚於現在"),
    ],
)
async def test_update_meal_session_given_draft_will_check_merged_times(
    async_client: AsyncClient, offsets: dict[str, int], message: str
) -> None:
    headers = await admin_headers(async_client)
    created = await create_meal_session(async_client, headers)
    url = f"{ADMIN_MEAL_SESSIONS}{created['id']}"
    payload = meal_session_payload(day=today_tpe() + timedelta(days=4), meal_type="dinner")

    updated = data_of(await async_client.patch(url, headers=headers, json=payload))
    no_change = data_of(await async_client.patch(url, headers=headers, json=payload))
    invalid_payload = _shift_times(payload, offsets)
    invalid = await async_client.patch(url, headers=headers, json={key: invalid_payload[key] for key in offsets})
    occupied = await create_meal_session(async_client, headers)
    conflict = await async_client.patch(url, headers=headers, json=meal_session_payload())

    assert (updated["service_date"], updated["meal_type"]) == (payload["service_date"], "dinner")
    assert no_change == updated
    _assert_error(invalid, 400, message)
    assert occupied["id"] != created["id"]
    _assert_error(conflict, 409, _SLOT_TAKEN_MESSAGE)
    assert data_of(await async_client.get(url, headers=headers)) == updated


@pytest.mark.parametrize("status", [MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED])
@pytest.mark.parametrize("field", ["service_date", "meal_type"])
async def test_update_meal_session_given_published_session_will_lock_date_and_meal_type(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, status: MealSessionStatus, field: str
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=status)
    url = f"{ADMIN_MEAL_SESSIONS}{meal_session_id}"
    payload = meal_session_payload()
    changed = {"service_date": (today_tpe() + timedelta(days=4)).isoformat(), "meal_type": "dinner"}

    conflict = await async_client.patch(url, headers=headers, json={field: changed[field]})
    new_times = _shift_times(payload, {"order_cutoff_at": 30, "pickup_start_at": 30, "pickup_end_at": 30})
    updated = data_of(await async_client.patch(url, headers=headers, json=new_times))
    unchanged = data_of(await async_client.patch(url, headers=headers, json=new_times))

    _assert_error(conflict, 409, "訂購餐次發布後不能修改供餐日或餐別")
    assert (updated["service_date"], updated["meal_type"], updated["status"]) == (
        payload["service_date"],
        "lunch",
        status,
    )
    for name in _TIME_FIELDS:
        assert datetime.fromisoformat(updated[name]) == datetime.fromisoformat(new_times[name])
    assert unchanged == updated


@pytest.mark.parametrize("include_unchanged_cutoff", [False, True])
async def test_update_meal_session_given_passed_cutoff_will_still_allow_pickup_change(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, include_unchanged_cutoff: bool
) -> None:
    headers = await admin_headers(async_client)
    cutoff = now_utc() - timedelta(hours=1)
    meal_session_id = await meal_session_factory.create(status=MealSessionStatus.PUBLISHED, order_cutoff_at=cutoff)
    url = f"{ADMIN_MEAL_SESSIONS}{meal_session_id}"

    before = data_of(await async_client.get(url, headers=headers))
    payload = _shift_times(meal_session_payload(), {"pickup_start_at": 30, "pickup_end_at": 30})
    patch = {field: payload[field] for field in ("pickup_start_at", "pickup_end_at")}
    if include_unchanged_cutoff:
        patch["order_cutoff_at"] = cutoff.astimezone(TPE_TZ).isoformat()
    updated = data_of(await async_client.patch(url, headers=headers, json=patch))

    assert (before["status"], before["is_accepting_orders"]) == ("published", False)
    assert updated["is_accepting_orders"] is False
    assert datetime.fromisoformat(updated["order_cutoff_at"]) == cutoff
    assert datetime.fromisoformat(updated["pickup_start_at"]) == datetime.fromisoformat(patch["pickup_start_at"])


@pytest.mark.parametrize("payload", [{"meal_type": "dinner"}, {}, {"meal_type": "lunch"}])
async def test_update_meal_session_given_cancelled_session_will_return_409(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, payload: dict[str, Any]
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=MealSessionStatus.CANCELLED)

    response = await async_client.patch(f"{ADMIN_MEAL_SESSIONS}{meal_session_id}", headers=headers, json=payload)

    _assert_error(response, 409, "已取消的訂購餐次不能修改")


@pytest.mark.parametrize("field", _REQUIRED_FIELDS)
async def test_update_meal_session_given_explicit_null_will_return_422(async_client: AsyncClient, field: str) -> None:
    headers = await admin_headers(async_client)
    created = await create_meal_session(async_client, headers)

    response = await async_client.patch(f"{ADMIN_MEAL_SESSIONS}{created['id']}", headers=headers, json={field: None})

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("status", [MealSessionStatus.DRAFT, MealSessionStatus.CLOSED])
async def test_publish_meal_session_given_draft_or_closed_will_publish(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    status: MealSessionStatus,
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=status)
    item = await create_menu_item(async_client, headers)
    await meal_session_item_factory.create(meal_session_id=meal_session_id, menu_item_id=item["id"])

    published = data_of(await _action(async_client, headers, meal_session_id, "publish"))

    assert (published["status"], published["is_accepting_orders"]) == ("published", True)


@pytest.mark.parametrize("status", [MealSessionStatus.DRAFT, MealSessionStatus.CLOSED])
async def test_publish_meal_session_given_passed_cutoff_will_return_409(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, status: MealSessionStatus
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=status, order_cutoff_at=now_utc() - timedelta(hours=1))

    response = await _action(async_client, headers, meal_session_id, "publish")

    _assert_error(response, 409, "已過收單截止，請先延後收單截止再發布")
    assert data_of(await _action(async_client, headers, meal_session_id, "get"))["status"] == status


async def test_close_meal_session_given_published_session_will_close(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=MealSessionStatus.PUBLISHED)

    closed = data_of(await _action(async_client, headers, meal_session_id, "close"))

    assert (closed["status"], closed["is_accepting_orders"]) == ("closed", False)


async def test_close_meal_session_given_passed_cutoff_will_return_409(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(
        status=MealSessionStatus.PUBLISHED, order_cutoff_at=now_utc() - timedelta(hours=1)
    )

    response = await _action(async_client, headers, meal_session_id, "close")

    _assert_error(response, 409, "已過收單截止，餐次已自動停止接單")
    assert data_of(await _action(async_client, headers, meal_session_id, "get"))["status"] == "published"


@pytest.mark.parametrize("status", [MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED])
@pytest.mark.parametrize("cutoff_passed", [False, True])
async def test_cancel_meal_session_given_published_or_closed_will_cancel(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, status: MealSessionStatus, cutoff_passed: bool
) -> None:
    headers = await admin_headers(async_client)
    cutoff = now_utc() - timedelta(hours=1) if cutoff_passed else None
    meal_session_id = await meal_session_factory.create(status=status, order_cutoff_at=cutoff)

    cancelled = data_of(await _action(async_client, headers, meal_session_id, "cancel"))
    recreated = await create_meal_session(async_client, headers)

    assert (cancelled["status"], cancelled["is_accepting_orders"]) == ("cancelled", False)
    assert recreated["id"] != meal_session_id
    assert data_of(await _action(async_client, headers, meal_session_id, "get"))["status"] == "cancelled"


async def test_delete_meal_session_given_draft_will_soft_delete(
    async_client: AsyncClient, transactional_session_factory: AsyncSessionFactory
) -> None:
    headers = await admin_headers(async_client)
    created = await create_meal_session(async_client, headers)

    assert data_of(await _action(async_client, headers, created["id"], "delete")) is True
    missing = await _action(async_client, headers, created["id"], "get")
    page = data_of(await async_client.get(ADMIN_MEAL_SESSIONS, headers=headers))
    async with transactional_session_factory() as session:
        deleted = await session.get(MealSession, created["id"])
        assert deleted is not None and deleted.deleted_at is not None
        assert deleted.deleted_at.utcoffset() == timedelta(0)

    _assert_error(missing, 404, _NOT_FOUND_MESSAGE)
    assert page["items"] == []
    assert (await create_meal_session(async_client, headers))["id"] != created["id"]


@pytest.mark.parametrize(
    "status,action",
    [
        (MealSessionStatus.PUBLISHED, "publish"),
        (MealSessionStatus.CANCELLED, "publish"),
        (MealSessionStatus.DRAFT, "close"),
        (MealSessionStatus.CLOSED, "close"),
        (MealSessionStatus.CANCELLED, "close"),
        (MealSessionStatus.DRAFT, "cancel"),
        (MealSessionStatus.CANCELLED, "cancel"),
        (MealSessionStatus.PUBLISHED, "delete"),
        (MealSessionStatus.CLOSED, "delete"),
        (MealSessionStatus.CANCELLED, "delete"),
    ],
)
async def test_meal_session_actions_given_disallowed_status_will_return_409(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, status: MealSessionStatus, action: str
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(status=status)
    before = data_of(await _action(async_client, headers, meal_session_id, "get"))

    response = await _action(async_client, headers, meal_session_id, action)

    _assert_error(response, 409, _ACTION_MESSAGES[action])
    assert data_of(await _action(async_client, headers, meal_session_id, "get")) == before


@pytest.mark.parametrize("deleted", [False, True])
@pytest.mark.parametrize("action", ["get", "patch", "delete", "publish", "close", "cancel"])
async def test_meal_session_endpoints_given_missing_or_deleted_id_will_return_404(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, deleted: bool, action: str
) -> None:
    headers = await admin_headers(async_client)
    meal_session_id = await meal_session_factory.create(deleted_at=now_utc()) if deleted else 2147483647

    response = await _action(async_client, headers, meal_session_id, action)

    _assert_error(response, 404, _NOT_FOUND_MESSAGE)


async def test_cancel_meal_session_given_active_carts_will_abandon_them(cart_setup: CartSetup) -> None:
    await cart_setup.settings(max_active_carts_per_user=1)
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal)
    other, other_headers = await cart_setup.user()
    first_cart = await cart_setup.seed(meal, {item: 1})
    second_cart = await cart_setup.seed(meal, {item: 2}, user_id=other)
    result = data_of(await cart_setup.client.post(f"{ADMIN_MEAL_SESSIONS}{meal}/cancel", headers=cart_setup.admin))
    assert result["status"] == MealSessionStatus.CANCELLED
    assert (await cart_setup.snapshot(first_cart))[0] == CartStatus.ABANDONED
    assert (await cart_setup.snapshot(second_cart))[0] == CartStatus.ABANDONED
    for headers in (cart_setup.headers, other_headers):
        carts = data_of(await cart_setup.client.get("/v1/restaurant/carts", headers=headers))
        assert carts["active_cart_count"] == 0
    next_meal = await cart_setup.meal(4)
    next_item, _ = await cart_setup.item(next_meal)
    for headers in (cart_setup.headers, other_headers):
        assert data_of(await cart_setup.put(next_meal, next_item, 1, headers))["total_quantity"] == 1
