"""後臺 Menu Item API（Slice 1-1，williamkai/fatkai-api#16 第 4 節情境）。

401／403 由 test_route_auth_matrix_api_integration.py 自動涵蓋全部 /v1/admin/ 路由。
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.features.restaurant.models import MenuItem
from tests.integration.api.restaurant_test_support import (
    ADMIN_MENU_ITEMS,
    admin_headers,
    create_menu_item,
    data_of,
    menu_item_payload,
)
from tests.support.integration_database import AsyncSessionFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_NOT_FOUND_MESSAGE = "菜色不存在或已刪除"
_DUPLICATE_NAME_MESSAGE = "已有同名菜色"
_REQUIRED_FIELDS = ("name", "price", "calories", "protein", "fat", "carbohydrates", "sodium", "is_active")


async def test_create_menu_item_given_valid_payload_will_return_created_item(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    payload = menu_item_payload(name="  雞腿便當  ")

    created = data_of(await async_client.post(ADMIN_MENU_ITEMS, headers=headers, json=payload))

    assert created["name"] == "雞腿便當"
    assert created["is_active"] is True
    expected = {k: v for k, v in payload.items() if k != "name"}
    assert {k: created[k] for k in expected} == expected
    assert {"id", "created_at", "updated_at"} <= created.keys()


async def test_create_menu_item_given_extra_decimal_places_will_round_half_up(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)

    created = await create_menu_item(async_client, headers, calories=512.35, protein=20.555, sodium=850.5)

    assert (created["calories"], created["protein"], created["sodium"]) == (512.4, 20.56, 851)


@pytest.mark.parametrize(
    "override",
    [
        {"price": 0},
        {"price": 10000},
        {"price": 120.5},
        {"calories": -1},
        {"calories": 10000},
        {"protein": 1000},
        {"fat": -0.5},
        {"carbohydrates": 1000},
        {"sodium": 100000},
        {"sodium": None},
        {"name": "   "},
        {"name": "名" * 51},
        {"description": "說" * 501},
    ],
)
async def test_create_menu_item_given_invalid_field_will_return_422(
    async_client: AsyncClient, override: dict[str, Any]
) -> None:
    headers = await admin_headers(async_client)

    response = await async_client.post(ADMIN_MENU_ITEMS, headers=headers, json=menu_item_payload(**override))

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_create_menu_item_given_duplicate_name_will_return_409(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    await create_menu_item(async_client, headers, name="Chicken Bento")

    response = await async_client.post(
        ADMIN_MENU_ITEMS, headers=headers, json=menu_item_payload(name=" chicken bento ")
    )

    assert response.status_code == 409
    assert (response.json()["code"], response.json()["message"]) == ("RES_CONFLICT", _DUPLICATE_NAME_MESSAGE)


async def test_create_menu_item_given_name_of_deleted_item_will_succeed(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    deleted = await create_menu_item(async_client, headers, name="排骨便當")
    data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{deleted['id']}", headers=headers))

    recreated = await create_menu_item(async_client, headers, name="排骨便當")

    assert recreated["id"] != deleted["id"]


async def test_list_menu_items_given_filters_will_exclude_deleted_items(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    active = await create_menu_item(async_client, headers, name="雞腿便當")
    inactive = await create_menu_item(async_client, headers, name="雞排便當", is_active=False)
    deleted = await create_menu_item(async_client, headers, name="雞絲飯")
    data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{deleted['id']}", headers=headers))

    async def listed_ids(**params: str) -> set[int]:
        page = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers, params=params))
        return {item["id"] for item in page["items"]}

    assert await listed_ids() == {active["id"], inactive["id"]}
    assert await listed_ids(keyword="") == {active["id"], inactive["id"]}
    assert await listed_ids(is_active="false") == {inactive["id"]}
    assert await listed_ids(keyword="腿") == {active["id"]}
    assert await listed_ids(keyword="%") == set()


async def test_list_menu_items_given_sort_and_page_size_will_paginate_in_order(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    first = await create_menu_item(async_client, headers, name="滷肉飯", price=50)
    second = await create_menu_item(async_client, headers, name="雞肉飯", price=50)
    third = await create_menu_item(async_client, headers, name="牛肉麵", price=180)
    params = {"sort_by": "price", "order": "asc", "per_page": "2"}

    page1 = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers, params=params))
    page2 = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers, params=params | {"page": "2"}))
    descending = data_of(
        await async_client.get(ADMIN_MENU_ITEMS, headers=headers, params={"sort_by": "price", "order": "desc"})
    )

    assert [item["id"] for item in page1["items"]] == [first["id"], second["id"]]
    assert [item["id"] for item in page2["items"]] == [third["id"]]
    assert (page1["total"], page1["total_pages"], page1["page"], page1["per_page"]) == (3, 2, 1, 2)
    assert [item["id"] for item in descending["items"]] == [third["id"], second["id"], first["id"]]


async def test_update_menu_item_given_partial_payload_will_change_only_given_fields(
    async_client: AsyncClient,
) -> None:
    headers = await admin_headers(async_client)
    created = await create_menu_item(async_client, headers)

    updated = data_of(
        await async_client.patch(f"{ADMIN_MENU_ITEMS}{created['id']}", headers=headers, json={"price": 135})
    )

    assert updated["price"] == 135
    unchanged = {k: v for k, v in created.items() if k not in {"price", "updated_at"}}
    assert {k: updated[k] for k in unchanged} == unchanged


async def test_update_menu_item_given_explicit_null_on_required_field_will_return_422(
    async_client: AsyncClient,
) -> None:
    headers = await admin_headers(async_client)
    created = await create_menu_item(async_client, headers, description="附湯")
    url = f"{ADMIN_MENU_ITEMS}{created['id']}"

    statuses = {
        f: (await async_client.patch(url, headers=headers, json={f: None})).status_code for f in _REQUIRED_FIELDS
    }
    cleared = data_of(await async_client.patch(url, headers=headers, json={"description": None}))

    assert statuses == dict.fromkeys(_REQUIRED_FIELDS, 422)
    assert cleared["description"] is None


async def test_update_menu_item_given_name_taken_by_another_item_will_return_409(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    await create_menu_item(async_client, headers, name="Pork Bento")
    target = await create_menu_item(async_client, headers, name="Fish Bento")
    url = f"{ADMIN_MENU_ITEMS}{target['id']}"

    conflict = await async_client.patch(url, headers=headers, json={"name": "pork bento"})
    own_name = data_of(await async_client.patch(url, headers=headers, json={"name": "FISH BENTO"}))

    assert conflict.status_code == 409
    assert conflict.json()["message"] == _DUPLICATE_NAME_MESSAGE
    assert own_name["name"] == "FISH BENTO"


async def test_delete_menu_item_given_existing_item_will_soft_delete(
    async_client: AsyncClient, transactional_session_factory: AsyncSessionFactory
) -> None:
    headers = await admin_headers(async_client)
    created = await create_menu_item(async_client, headers)
    url = f"{ADMIN_MENU_ITEMS}{created['id']}"

    assert data_of(await async_client.delete(url, headers=headers)) is True

    assert (await async_client.get(url, headers=headers)).status_code == 404
    listed = data_of(await async_client.get(ADMIN_MENU_ITEMS, headers=headers))
    assert created["id"] not in {item["id"] for item in listed["items"]}
    async with transactional_session_factory() as session:
        row = await session.get(MenuItem, created["id"])
    assert row is not None
    assert row.deleted_at is not None


async def test_menu_item_endpoints_given_missing_or_deleted_id_will_return_404(async_client: AsyncClient) -> None:
    headers = await admin_headers(async_client)
    deleted = await create_menu_item(async_client, headers)
    data_of(await async_client.delete(f"{ADMIN_MENU_ITEMS}{deleted['id']}", headers=headers))

    responses = []
    for menu_item_id in (deleted["id"], deleted["id"] + 1000):
        url = f"{ADMIN_MENU_ITEMS}{menu_item_id}"
        responses.append(await async_client.get(url, headers=headers))
        responses.append(await async_client.patch(url, headers=headers, json={"price": 99}))
        responses.append(await async_client.delete(url, headers=headers))

    assert [(r.status_code, r.json()["message"]) for r in responses] == [(404, _NOT_FOUND_MESSAGE)] * 6
