"""顧客端餐次列表與菜單 API（issue #21 第 4 節）；401 由既有 route auth matrix 涵蓋。"""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import MealSessionStatus, MealType
from app.utils.date_utils import TPE_TZ, now_utc, today_tpe
from tests.integration.api.restaurant_cart_test_support import CartSetup
from tests.integration.api.restaurant_cart_test_support import (
    cart_setup as cart_setup,  # noqa: PLC0414
)
from tests.integration.api.restaurant_test_support import (
    ADMIN_MENU_ITEMS,
    admin_headers,
    create_menu_item,
    data_of,
)
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, MealSessionFactory, MealSessionItemFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_SESSIONS = f"{settings.API_V1_STR}/restaurant/sessions/"
_UNAVAILABLE = "訂購餐次不存在或未開放"
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_SESSION_KEYS = {
    "id",
    "service_date",
    "meal_type",
    "order_cutoff_at",
    "pickup_start_at",
    "pickup_end_at",
    "is_accepting_orders",
}
_ENTRY_KEYS = {
    "id",
    "menu_item_id",
    "name",
    "description",
    "price",
    "image_url",
    "calories",
    "protein",
    "fat",
    "carbohydrates",
    "sodium",
    "is_open_for_new",
    "available_qty",
}


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


async def _customer_headers(client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    """沒有任何模組的一般 User（規則 1：只要登入）。"""
    credentials = await api_user_factory.create(module_codes=frozenset())
    return auth_headers(await async_login(client, credentials))


def _tpe(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=TPE_TZ)


async def _create_accepting(
    factory: MealSessionFactory, day: date, meal_type: MealType = MealType.LUNCH, pickup_hour: int = 11
) -> int:
    return await factory.create(
        service_date=day,
        meal_type=meal_type,
        status=MealSessionStatus.PUBLISHED,
        order_cutoff_at=_tpe(day, pickup_hour - 1),
        pickup_start_at=_tpe(day, pickup_hour),
        pickup_end_at=_tpe(day, pickup_hour + 2),
    )


async def _create_deleted_menu_item(client: AsyncClient, headers: dict[str, str], name: str) -> dict[str, Any]:
    """先建立再刪除；刪除時尚未加入任何餐次，所以不會被 #19 規則 7 擋下。"""
    menu = await create_menu_item(client, headers, name=name)
    data_of(await client.delete(f"{ADMIN_MENU_ITEMS}{menu['id']}", headers=headers))
    return menu


async def test_list_restaurant_sessions_given_mixed_statuses_will_return_only_accepting_sessions(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, meal_session_factory: MealSessionFactory
) -> None:
    today = today_tpe()
    accepting_id = await _create_accepting(meal_session_factory, today + timedelta(days=3))
    await meal_session_factory.create(service_date=today + timedelta(days=3), meal_type=MealType.DINNER)
    await meal_session_factory.create(service_date=today - timedelta(days=1), status=MealSessionStatus.PUBLISHED)
    await meal_session_factory.create(service_date=today + timedelta(days=4), status=MealSessionStatus.CLOSED)
    await meal_session_factory.create(service_date=today + timedelta(days=5), status=MealSessionStatus.CANCELLED)
    await meal_session_factory.create(service_date=today + timedelta(days=6), deleted_at=now_utc())
    headers = await _customer_headers(async_client, api_user_factory)

    page = data_of(await async_client.get(_SESSIONS, headers=headers))

    assert [item["id"] for item in page["items"]] == [accepting_id]
    assert set(page["items"][0]) == _SESSION_KEYS
    assert page["items"][0]["is_accepting_orders"] is True
    assert page["total"] == 1


async def test_list_restaurant_sessions_given_multiple_sessions_will_sort_and_paginate(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, meal_session_factory: MealSessionFactory
) -> None:
    day = today_tpe() + timedelta(days=2)
    # 先建晚餐，確認同一天依取餐開始時間排序，而不是依 id
    dinner = await _create_accepting(meal_session_factory, day, MealType.DINNER, pickup_hour=17)
    lunch = await _create_accepting(meal_session_factory, day, MealType.LUNCH, pickup_hour=11)
    later = await _create_accepting(meal_session_factory, day + timedelta(days=2), MealType.BREAKFAST, pickup_hour=8)
    earlier = await _create_accepting(meal_session_factory, day + timedelta(days=1), MealType.LUNCH)
    headers = await _customer_headers(async_client, api_user_factory)

    first = data_of(await async_client.get(_SESSIONS, headers=headers, params={"per_page": 2}))
    second = data_of(await async_client.get(_SESSIONS, headers=headers, params={"per_page": 2, "page": 2}))

    assert [item["id"] for item in first["items"] + second["items"]] == [lunch, dinner, earlier, later]
    assert (first["total"], first["total_pages"], second["page"]) == (4, 2, 2)


@pytest.mark.parametrize("params", [{"page": 0}, {"per_page": 0}, {"per_page": 101}])
async def test_list_restaurant_sessions_given_invalid_pagination_will_return_422(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, params: dict[str, int]
) -> None:
    headers = await _customer_headers(async_client, api_user_factory)

    response = await async_client.get(_SESSIONS, headers=headers, params=params)

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_restaurant_menu_given_user_without_modules_will_return_200(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, meal_session_factory: MealSessionFactory
) -> None:
    session_id = await _create_accepting(meal_session_factory, today_tpe() + timedelta(days=3))
    headers = await _customer_headers(async_client, api_user_factory)

    listed = await async_client.get(_SESSIONS, headers=headers)
    menu = await async_client.get(f"{_SESSIONS}{session_id}", headers=headers)

    assert (listed.status_code, menu.status_code) == (200, 200)


async def test_get_restaurant_session_menu_given_accepting_session_will_return_visible_items(  # noqa: PLR0913
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    upload_dir: Path,
) -> None:
    admin = await admin_headers(async_client)
    session_id = await _create_accepting(meal_session_factory, today_tpe() + timedelta(days=3))
    normal = await create_menu_item(async_client, admin, name="雞腿便當")
    image = data_of(
        await async_client.patch(
            f"{ADMIN_MENU_ITEMS}{normal['id']}/image",
            headers=admin,
            files={"file": ("menu-item.png", _MINIMAL_PNG, "image/png")},
        )
    )
    deleted = await _create_deleted_menu_item(async_client, admin, "排骨便當")
    inactive = await create_menu_item(async_client, admin, name="魚排便當", is_active=False, description=None)
    stopped = await create_menu_item(async_client, admin, name="素食便當")
    normal_entry = await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=normal["id"])
    await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=deleted["id"])
    await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=inactive["id"])
    await meal_session_item_factory.create(
        meal_session_id=session_id, menu_item_id=stopped["id"], is_open_for_new=False
    )
    headers = await _customer_headers(async_client, api_user_factory)

    menu = data_of(await async_client.get(f"{_SESSIONS}{session_id}", headers=headers))

    assert set(menu) == _SESSION_KEYS | {"items"}
    assert (menu["id"], menu["is_accepting_orders"]) == (session_id, True)
    assert [entry["menu_item_id"] for entry in menu["items"]] == [normal["id"], inactive["id"], stopped["id"]]
    assert all(set(entry) == _ENTRY_KEYS for entry in menu["items"])
    assert menu["items"][0] == {
        "id": normal_entry,
        "menu_item_id": normal["id"],
        "name": "雞腿便當",
        "description": "附三樣配菜",
        "price": 120,
        "image_url": image["url"],
        "calories": 650.5,
        "protein": 32.25,
        "fat": 20.5,
        "carbohydrates": 80.75,
        "sodium": 900,
        "is_open_for_new": True,
        "available_qty": 30,
    }
    assert (menu["items"][1]["description"], menu["items"][1]["image_url"]) == (None, None)
    assert [entry["is_open_for_new"] for entry in menu["items"]] == [True, True, False]
    # 圖片是公開檔案，一般 User 讀得到（前端審查 A-3）
    assert (await async_client.get(image["url"], headers=headers)).status_code == 200


async def test_get_restaurant_session_menu_given_sold_quantities_will_floor_available_qty_at_zero(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
) -> None:
    admin = await admin_headers(async_client)
    session_id = await _create_accepting(meal_session_factory, today_tpe() + timedelta(days=3))
    # 備料 5、已售 8：模擬第 7 批無法供餐取消把備料量調到已售以下
    for index, (capacity, sold_qty) in enumerate([(30, 0), (10, 10), (5, 8)]):
        menu = await create_menu_item(async_client, admin, name=f"便當{index}")
        await meal_session_item_factory.create(
            meal_session_id=session_id, menu_item_id=menu["id"], capacity=capacity, sold_qty=sold_qty
        )
    headers = await _customer_headers(async_client, api_user_factory)

    menu = data_of(await async_client.get(f"{_SESSIONS}{session_id}", headers=headers))

    assert [entry["available_qty"] for entry in menu["items"]] == [30, 0, 0]


@pytest.mark.parametrize("past_cutoff", [True, False])
async def test_get_restaurant_session_menu_given_not_accepting_session_will_return_flag_false(  # noqa: PLR0913
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    past_cutoff: bool,
) -> None:
    admin = await admin_headers(async_client)
    if past_cutoff:
        session_id = await meal_session_factory.create(
            service_date=today_tpe() - timedelta(days=1), status=MealSessionStatus.PUBLISHED
        )
    else:
        session_id = await meal_session_factory.create(status=MealSessionStatus.CLOSED)
    menu_item = await create_menu_item(async_client, admin)
    await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=menu_item["id"])
    headers = await _customer_headers(async_client, api_user_factory)

    menu = data_of(await async_client.get(f"{_SESSIONS}{session_id}", headers=headers))

    assert menu["is_accepting_orders"] is False
    assert [entry["menu_item_id"] for entry in menu["items"]] == [menu_item["id"]]


@pytest.mark.parametrize("kind", ["draft", "cancelled", "deleted", "missing"])
async def test_get_restaurant_session_menu_given_hidden_session_will_return_404(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    meal_session_factory: MealSessionFactory,
    kind: str,
) -> None:
    if kind == "missing":
        session_id = 2_000_000_000
    elif kind == "deleted":
        session_id = await meal_session_factory.create(deleted_at=now_utc())
    else:
        status = MealSessionStatus.DRAFT if kind == "draft" else MealSessionStatus.CANCELLED
        session_id = await meal_session_factory.create(status=status)
    headers = await _customer_headers(async_client, api_user_factory)

    response = await async_client.get(f"{_SESSIONS}{session_id}", headers=headers)

    assert response.status_code == 404, response.text
    assert (response.json()["code"], response.json()["message"]) == ("RES_NOT_FOUND", _UNAVAILABLE)


async def test_get_restaurant_session_menu_given_reservations_will_subtract_active_holds(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal, capacity=10, sold=2)
    other, _ = await cart_setup.user()
    expired, _ = await cart_setup.user()
    await cart_setup.seed(meal, {item: 3})
    await cart_setup.seed(meal, {item: 1}, user_id=other)
    await cart_setup.seed(meal, {item: 4}, user_id=expired, expires_at=now_utc() - timedelta(seconds=1))
    menu = data_of(await cart_setup.client.get(f"{_SESSIONS}{meal}", headers=cart_setup.headers))
    assert menu["items"][0]["available_qty"] == 4
