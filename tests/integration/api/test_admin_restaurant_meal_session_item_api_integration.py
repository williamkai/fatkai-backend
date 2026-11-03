"""後臺餐次備料量 API（issue #19 第 4 節）。"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import MealSessionStatus, MealType
from app.utils.date_utils import now_utc, today_tpe
from tests.integration.api.restaurant_cart_test_support import CartSetup
from tests.integration.api.restaurant_cart_test_support import (
    cart_setup as cart_setup,  # noqa: PLC0414
)
from tests.integration.api.restaurant_test_support import (
    ADMIN_MEAL_SESSIONS,
    ADMIN_MENU_ITEMS,
    admin_headers,
    create_meal_session,
    create_menu_item,
    data_of,
)
from tests.utility.factory import MealSessionFactory, MealSessionItemFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_SESSION_MISSING = "訂購餐次不存在或已刪除"
_ITEM_MISSING = "這道菜色不在此訂購餐次中"
_MENU_MISSING = "菜色不存在或已刪除"
_CANCELLED = "已取消的訂購餐次不能修改"


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


def _items_path(meal_session_id: int) -> str:
    return f"{ADMIN_MEAL_SESSIONS}{meal_session_id}/items/"


def _assert_error(response: Response, status: int, message: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == {404: "RES_NOT_FOUND", 409: "RES_CONFLICT"}[status]
    assert response.json()["message"] == message


async def _add(client: AsyncClient, headers: dict[str, str], session_id: int, menu_item_id: int) -> dict[str, Any]:
    return data_of(
        await client.post(_items_path(session_id), headers=headers, json={"menu_item_id": menu_item_id, "capacity": 30})
    )


async def test_add_meal_session_item_given_active_menu_item_will_return_item(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    image = data_of(
        await async_client.patch(
            f"{ADMIN_MENU_ITEMS}{menu['id']}/image",
            headers=headers,
            files={"file": ("menu-item.png", _MINIMAL_PNG, "image/png")},
        )
    )

    added = await _add(async_client, headers, session["id"], menu["id"])

    assert added["meal_session_id"] == session["id"]
    assert (added["capacity"], added["sold_qty"], added["is_open_for_new"]) == (30, 0, True)
    assert added["reserved_qty"] == 0
    assert added["menu_item"] == {
        "id": menu["id"],
        "name": menu["name"],
        "price": menu["price"],
        "image_url": image["url"],
        "is_active": True,
        "is_deleted": False,
    }
    assert {"id", "created_at", "updated_at"} <= added.keys()
    assert (upload_dir / image["url"].rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG


@pytest.mark.parametrize(
    "payload",
    [
        {"menu_item_id": 1, "capacity": 0},
        {"menu_item_id": 1, "capacity": 10000},
        {"menu_item_id": 1, "capacity": 1.5},
        {"menu_item_id": 1},
        {"capacity": 30},
    ],
)
async def test_add_meal_session_item_given_invalid_field_will_return_422(
    async_client: AsyncClient, payload: dict[str, Any]
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    response = await async_client.post(_items_path(session["id"]), headers=headers, json=payload)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("deleted", [False, True])
async def test_add_meal_session_item_given_missing_menu_item_will_return_404(
    async_client: AsyncClient, deleted: bool
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu_id = 2147483647
    if deleted:
        menu = await create_menu_item(async_client, headers)
        menu_id = menu["id"]
        assert data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{menu_id}", headers=headers)) is True
    response = await async_client.post(
        _items_path(session["id"]), headers=headers, json={"menu_item_id": menu_id, "capacity": 30}
    )
    _assert_error(response, 404, _MENU_MISSING)


async def test_add_meal_session_item_given_inactive_menu_item_will_return_409(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers, is_active=False)
    response = await async_client.post(
        _items_path(session["id"]), headers=headers, json={"menu_item_id": menu["id"], "capacity": 30}
    )
    _assert_error(response, 409, "此菜色已停用，不能加入訂購餐次")


async def test_add_meal_session_item_given_duplicate_menu_item_will_return_409(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    first = await create_meal_session(async_client, headers)
    second = await create_meal_session(async_client, headers, meal_type="dinner")
    menu = await create_menu_item(async_client, headers)
    await _add(async_client, headers, first["id"], menu["id"])
    response = await async_client.post(
        _items_path(first["id"]), headers=headers, json={"menu_item_id": menu["id"], "capacity": 30}
    )
    _assert_error(response, 409, "這道菜色已在此訂購餐次中")
    assert (await _add(async_client, headers, second["id"], menu["id"]))["menu_item"]["id"] == menu["id"]


async def test_add_meal_session_item_given_fifty_items_will_return_409(
    async_client: AsyncClient, meal_session_item_factory: MealSessionItemFactory
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    for index in range(50):
        menu = await create_menu_item(async_client, headers, name=f"菜色 {index}")
        await meal_session_item_factory.create(meal_session_id=session["id"], menu_item_id=menu["id"])
    extra = await create_menu_item(async_client, headers, name="第 51 道菜")

    response = await async_client.post(
        _items_path(session["id"]), headers=headers, json={"menu_item_id": extra["id"], "capacity": 30}
    )

    _assert_error(response, 409, "每個訂購餐次最多 50 道菜色")
    assert len(data_of(await async_client.get(_items_path(session["id"]), headers=headers))) == 50


@pytest.mark.parametrize("status", [MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED])
@pytest.mark.parametrize("cutoff_passed", [False, True])
async def test_add_meal_session_item_given_published_or_closed_session_will_succeed(
    async_client: AsyncClient, meal_session_factory: MealSessionFactory, status: MealSessionStatus, cutoff_passed: bool
) -> None:
    headers = await admin_headers(async_client)
    cutoff = now_utc() - timedelta(hours=1) if cutoff_passed else None
    session_id = await meal_session_factory.create(status=status, order_cutoff_at=cutoff)
    menu = await create_menu_item(async_client, headers)
    assert (await _add(async_client, headers, session_id, menu["id"]))["menu_item"]["id"] == menu["id"]


async def test_list_meal_session_items_given_items_will_return_only_this_session(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    first = await create_meal_session(async_client, headers)
    second = await create_meal_session(async_client, headers, meal_type="dinner")
    menus = [await create_menu_item(async_client, headers, name=f"菜色 {index}") for index in range(4)]
    added = [await _add(async_client, headers, first["id"], menu["id"]) for menu in menus[:3]]
    await _add(async_client, headers, second["id"], menus[3]["id"])
    data_of(await async_client.patch(f"{ADMIN_MENU_ITEMS}{menus[1]['id']}", headers=headers, json={"is_active": False}))

    listed = data_of(await async_client.get(_items_path(first["id"]), headers=headers))

    assert [item["id"] for item in listed] == [item["id"] for item in added]
    assert [item["menu_item"]["id"] for item in listed] == [menu["id"] for menu in menus[:3]]
    assert listed[1]["menu_item"]["is_active"] is False


async def test_update_meal_session_item_given_capacity_below_sold_will_return_409(
    async_client: AsyncClient, meal_session_item_factory: MealSessionItemFactory
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    item_id = await meal_session_item_factory.create(
        meal_session_id=session["id"], menu_item_id=menu["id"], capacity=10, sold_qty=5
    )
    url = f"{_items_path(session['id'])}{item_id}"

    increased = data_of(await async_client.patch(url, headers=headers, json={"capacity": 20}))
    at_sold = data_of(await async_client.patch(url, headers=headers, json={"capacity": 5}))
    below = await async_client.patch(url, headers=headers, json={"capacity": 4})

    assert increased["capacity"] == 20
    assert at_sold["capacity"] == 5
    _assert_error(below, 409, "備料量不能低於已售出與保留中的份數")
    assert data_of(await async_client.get(_items_path(session["id"]), headers=headers))[0]["capacity"] == 5
    other_menu = await create_menu_item(async_client, headers, name="供餐取消後的菜色")
    other_id = await meal_session_item_factory.create(
        meal_session_id=session["id"], menu_item_id=other_menu["id"], capacity=2, sold_qty=5
    )
    raised = data_of(
        await async_client.patch(f"{_items_path(session['id'])}{other_id}", headers=headers, json={"capacity": 4})
    )
    assert raised["capacity"] == 4


async def test_update_meal_session_item_given_open_flag_will_toggle(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    item = await _add(async_client, headers, session["id"], menu["id"])
    url = f"{_items_path(session['id'])}{item['id']}"

    closed = data_of(await async_client.patch(url, headers=headers, json={"is_open_for_new": False}))
    opened = data_of(await async_client.patch(url, headers=headers, json={"is_open_for_new": True}))
    unchanged = data_of(await async_client.patch(url, headers=headers, json={"is_open_for_new": True, "capacity": 30}))

    assert closed["is_open_for_new"] is False
    assert opened["is_open_for_new"] is True
    assert unchanged == opened


@pytest.mark.parametrize(
    "payload",
    [
        {"capacity": None},
        {"is_open_for_new": None},
        {"capacity": 0},
        {"capacity": 10000},
        {"capacity": 1.5},
    ],
)
async def test_update_meal_session_item_given_invalid_field_will_return_422(
    async_client: AsyncClient, payload: dict[str, Any]
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    item = await _add(async_client, headers, session["id"], menu["id"])
    response = await async_client.patch(f"{_items_path(session['id'])}{item['id']}", headers=headers, json=payload)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_remove_meal_session_item_given_unsold_item_will_delete(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    item = await _add(async_client, headers, session["id"], menu["id"])

    assert data_of(await async_client.delete(f"{_items_path(session['id'])}{item['id']}", headers=headers)) is True
    assert data_of(await async_client.get(_items_path(session["id"]), headers=headers)) == []
    recreated = await _add(async_client, headers, session["id"], menu["id"])
    assert recreated["id"] != item["id"]


async def test_remove_meal_session_item_given_sold_item_will_return_409(
    async_client: AsyncClient, meal_session_item_factory: MealSessionItemFactory
) -> None:
    headers = await admin_headers(async_client)
    session = await create_meal_session(async_client, headers)
    menu = await create_menu_item(async_client, headers)
    item_id = await meal_session_item_factory.create(meal_session_id=session["id"], menu_item_id=menu["id"], sold_qty=1)
    response = await async_client.delete(f"{_items_path(session['id'])}{item_id}", headers=headers)
    _assert_error(response, 409, "已有人購買或保留的菜色不能移除，請改為停止新增")
    assert data_of(await async_client.get(_items_path(session["id"]), headers=headers))[0]["id"] == item_id


async def test_meal_session_item_writes_given_cancelled_session_will_return_409(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
) -> None:
    headers = await admin_headers(async_client)
    session_id = await meal_session_factory.create(status=MealSessionStatus.CANCELLED)
    first = await create_menu_item(async_client, headers)
    second = await create_menu_item(async_client, headers, name="另一道菜")
    item_id = await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=first["id"])
    path = _items_path(session_id)

    add = await async_client.post(path, headers=headers, json={"menu_item_id": second["id"], "capacity": 30})
    patch = await async_client.patch(f"{path}{item_id}", headers=headers, json={"is_open_for_new": False})
    unchanged = await async_client.patch(f"{path}{item_id}", headers=headers, json={"capacity": 30})
    delete = await async_client.delete(f"{path}{item_id}", headers=headers)

    for response in (add, patch, unchanged, delete):
        _assert_error(response, 409, _CANCELLED)
    listed = data_of(await async_client.get(path, headers=headers))
    assert len(listed) == 1 and listed[0]["is_open_for_new"] is True


@pytest.mark.parametrize(
    "kind,action",
    [(kind, action) for kind in ("session", "deleted_session") for action in ("list", "add", "patch", "delete")]
    + [(kind, action) for kind in ("item", "other_session_item") for action in ("patch", "delete")],
)
async def test_meal_session_item_endpoints_given_missing_ids_will_return_404(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    kind: str,
    action: str,
) -> None:
    headers = await admin_headers(async_client)
    first = await create_meal_session(async_client, headers)
    second = await create_meal_session(async_client, headers, meal_type="dinner")
    menu = await create_menu_item(async_client, headers)
    other_id = await meal_session_item_factory.create(meal_session_id=second["id"], menu_item_id=menu["id"])
    deleted_id = await meal_session_factory.create(meal_type=MealType.SNACK, deleted_at=now_utc())
    session_id: int = first["id"]
    if kind == "session":
        session_id = 2147483647
    elif kind == "deleted_session":
        session_id = deleted_id
    item_id = other_id if kind == "other_session_item" else 2147483647
    path = _items_path(session_id)

    if action == "list":
        response = await async_client.get(path, headers=headers)
    elif action == "add":
        response = await async_client.post(path, headers=headers, json={"menu_item_id": menu["id"], "capacity": 30})
    elif action == "patch":
        response = await async_client.patch(f"{path}{item_id}", headers=headers, json={"capacity": 10})
    else:
        response = await async_client.delete(f"{path}{item_id}", headers=headers)
    _assert_error(response, 404, _SESSION_MISSING if kind in {"session", "deleted_session"} else _ITEM_MISSING)


@pytest.mark.parametrize("status", [MealSessionStatus.DRAFT, MealSessionStatus.CLOSED])
async def test_publish_meal_session_given_no_open_item_will_return_409(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    status: MealSessionStatus,
) -> None:
    headers = await admin_headers(async_client)
    session_id = await meal_session_factory.create(status=status)
    menu = await create_menu_item(async_client, headers)
    url = f"{ADMIN_MEAL_SESSIONS}{session_id}/publish"
    missing = await async_client.post(url, headers=headers)
    item_id = await meal_session_item_factory.create(
        meal_session_id=session_id, menu_item_id=menu["id"], is_open_for_new=False
    )
    closed = await async_client.post(url, headers=headers)
    data_of(
        await async_client.patch(f"{_items_path(session_id)}{item_id}", headers=headers, json={"is_open_for_new": True})
    )
    published = data_of(await async_client.post(url, headers=headers))

    for response in (missing, closed):
        _assert_error(response, 409, "至少要有一道開放新增的菜色才能發布")
    assert published["status"] == "published"


async def test_publish_meal_session_given_only_deleted_menu_item_open_will_return_409(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
) -> None:
    """issue #21 規則 8：已刪除的 Menu Item 不算開放新增的菜色（#19 已知邊界）。"""
    headers = await admin_headers(async_client)
    session_id = await meal_session_factory.create()
    deleted = await create_menu_item(async_client, headers, name="排骨便當")
    data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{deleted['id']}", headers=headers))
    stopped = await create_menu_item(async_client, headers, name="雞腿便當")
    await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=deleted["id"])
    await meal_session_item_factory.create(
        meal_session_id=session_id, menu_item_id=stopped["id"], is_open_for_new=False
    )

    response = await async_client.post(f"{ADMIN_MEAL_SESSIONS}{session_id}/publish", headers=headers)
    current = data_of(await async_client.get(f"{ADMIN_MEAL_SESSIONS}{session_id}", headers=headers))

    _assert_error(response, 409, "至少要有一道開放新增的菜色才能發布")
    assert current["status"] == "draft"


@pytest.mark.parametrize(
    "day_offset,status,deleted,blocked",
    [
        (0, MealSessionStatus.DRAFT, False, True),
        (0, MealSessionStatus.PUBLISHED, False, True),
        (0, MealSessionStatus.CLOSED, False, True),
        (1, MealSessionStatus.DRAFT, False, True),
        (1, MealSessionStatus.PUBLISHED, False, True),
        (1, MealSessionStatus.CLOSED, False, True),
        (-1, MealSessionStatus.DRAFT, False, False),
        (-1, MealSessionStatus.PUBLISHED, False, False),
        (-1, MealSessionStatus.CLOSED, False, False),
        (1, MealSessionStatus.CANCELLED, False, False),
        (1, MealSessionStatus.DRAFT, True, False),
    ],
)
async def test_delete_menu_item_given_used_by_upcoming_session_will_return_409(
    async_client: AsyncClient,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    monkeypatch: pytest.MonkeyPatch,
    day_offset: int,
    status: MealSessionStatus,
    deleted: bool,
    blocked: bool,
) -> None:
    headers = await admin_headers(async_client)
    today = today_tpe()
    monkeypatch.setattr("app.features.restaurant.services.menu_item_service.today_tpe", lambda: today)
    session_id = await meal_session_factory.create(
        service_date=today + timedelta(days=day_offset), status=status, deleted_at=now_utc() if deleted else None
    )
    menu = await create_menu_item(async_client, headers)
    await meal_session_item_factory.create(meal_session_id=session_id, menu_item_id=menu["id"])

    response = await async_client.delete(f"{ADMIN_MENU_ITEMS}{menu['id']}", headers=headers)

    if blocked:
        _assert_error(response, 409, "仍有訂購餐次使用此菜色，無法刪除；請改為停用")
    else:
        assert data_of(response) is True
    listed_response = await async_client.get(_items_path(session_id), headers=headers)
    if deleted:
        _assert_error(listed_response, 404, _SESSION_MISSING)
    else:
        listed = data_of(listed_response)
        if blocked:
            assert listed[0]["menu_item"]["is_deleted"] is False
        else:
            assert listed[0]["menu_item"]["is_deleted"] is True


async def test_list_meal_session_items_given_reservations_will_return_reserved_qty(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal, capacity=10, sold=2)
    other, _ = await cart_setup.user()
    await cart_setup.seed(meal, {item: 3})
    await cart_setup.seed(meal, {item: 4}, user_id=other, expires_at=now_utc() - timedelta(seconds=1))
    items = data_of(await cart_setup.client.get(_items_path(meal), headers=cart_setup.admin))
    assert (items[0]["sold_qty"], items[0]["reserved_qty"]) == (2, 3)


async def test_update_meal_session_item_given_capacity_below_sold_and_reserved_will_return_409(
    cart_setup: CartSetup,
) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal, capacity=10, sold=2)
    await cart_setup.seed(meal, {item: 3})
    path = f"{_items_path(meal)}{item}"
    rejected = await cart_setup.client.patch(path, headers=cart_setup.admin, json={"capacity": 4})
    _assert_error(rejected, 409, "備料量不能低於已售出與保留中的份數")
    accepted = data_of(await cart_setup.client.patch(path, headers=cart_setup.admin, json={"capacity": 5}))
    assert (accepted["capacity"], accepted["reserved_qty"]) == (5, 3)


async def test_remove_meal_session_item_given_active_reservation_will_return_409(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    active_item, _ = await cart_setup.item(meal)
    expired_item, _ = await cart_setup.item(meal)
    other, _ = await cart_setup.user()
    await cart_setup.seed(meal, {active_item: 1})
    expired_cart = await cart_setup.seed(
        meal, {expired_item: 1}, user_id=other, expires_at=now_utc() - timedelta(seconds=1)
    )
    rejected = await cart_setup.client.delete(f"{_items_path(meal)}{active_item}", headers=cart_setup.admin)
    _assert_error(rejected, 409, "已有人購買或保留的菜色不能移除，請改為停止新增")
    assert (
        data_of(await cart_setup.client.delete(f"{_items_path(meal)}{expired_item}", headers=cart_setup.admin)) is True
    )
    assert (await cart_setup.snapshot(expired_cart))[2] == 0
