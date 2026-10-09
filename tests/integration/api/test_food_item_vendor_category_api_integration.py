from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.integration.api.nutrition_catalog_test_support import (
    ADMIN_CATEGORIES,
    ADMIN_VENDORS,
    USER_FOODS,
    admin_headers,
    create_category,
    create_vendor,
    data_of,
    unique_suffix,
)
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _food(name: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "calories": 100, "protein": 1, "fat": 1, "carbohydrates": 1, **extra}


async def _user_headers(client: AsyncClient, factory: ApiUserFactory) -> dict[str, str]:
    credentials = await factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    return auth_headers(await async_login(client, credentials))


def _brief(vendor: dict[str, Any]) -> dict[str, Any]:
    return {"id": vendor["id"], "name": vendor["name"]}


async def test_create_food_given_vendor_and_category_will_return_fork_with_labels(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    body = _food(
        f"自建{unique_suffix()}", vendor_ids=[vendor["id"]], category_id=category["id"], allergens=["milk", "milk"]
    )

    created = data_of(await async_client.post(USER_FOODS, headers=headers, json=body))

    assert created["vendors"] == [_brief(vendor)]
    assert created["category_name"] == category["name"]
    assert created["source_label"] == vendor["name"]
    assert created["allergens"] == ["milk"]
    assert created["is_public"] is False


async def test_create_food_given_two_vendors_will_label_both_and_match_either_filter(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor_a = await create_vendor(async_client, admin)
    vendor_b = await create_vendor(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    name = f"統一豆漿{unique_suffix()}"
    body = _food(name, brand="統一", vendor_ids=[vendor_a["id"], vendor_b["id"]])

    created = data_of(await async_client.post(USER_FOODS, headers=headers, json=body))

    assert created["vendors"] == [_brief(vendor_a), _brief(vendor_b)]
    assert created["source_label"] == f"{vendor_a['name']}、{vendor_b['name']}｜統一"
    for vendor in (vendor_a, vendor_b):
        found = data_of(await async_client.get(USER_FOODS, headers=headers, params={"vendor_id": vendor["id"]}))
        assert name in {item["name"] for item in found["items"]}


async def test_search_foods_given_vendor_id_will_exclude_foods_of_other_vendors(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor_a = await create_vendor(async_client, admin)
    vendor_b = await create_vendor(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    mine = f"只在A{unique_suffix()}"
    other = f"只在B{unique_suffix()}"
    data_of(await async_client.post(USER_FOODS, headers=headers, json=_food(mine, vendor_ids=[vendor_a["id"]])))
    data_of(await async_client.post(USER_FOODS, headers=headers, json=_food(other, vendor_ids=[vendor_b["id"]])))

    found = data_of(
        await async_client.get(USER_FOODS, headers=headers, params={"vendor_id": vendor_a["id"], "scope": "smart"})
    )

    assert [item["name"] for item in found["items"]] == [mine]


async def test_search_foods_given_channel_will_match_by_vendor_channel(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    store = await create_vendor(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    name = f"超商商品{unique_suffix()}"
    data_of(await async_client.post(USER_FOODS, headers=headers, json=_food(name, vendor_ids=[store["id"]])))

    in_channel = data_of(
        await async_client.get(
            USER_FOODS, headers=headers, params={"channel": "convenience_store", "keyword": name, "scope": "smart"}
        )
    )
    elsewhere = data_of(
        await async_client.get(
            USER_FOODS, headers=headers, params={"channel": "supermarket", "keyword": name, "scope": "smart"}
        )
    )

    assert [item["name"] for item in in_channel["items"]] == [name]
    assert elsewhere["items"] == []


async def test_fork_given_public_food_with_vendors_will_copy_them_and_ignore_later_changes(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor_a = await create_vendor(async_client, admin)
    vendor_b = await create_vendor(async_client, admin)
    creator = await _user_headers(async_client, api_user_factory)
    follower = await _user_headers(async_client, api_user_factory)
    name = f"共筆商品{unique_suffix()}"
    root_id = data_of(
        await async_client.post(USER_FOODS, headers=creator, json=_food(name, vendor_ids=[vendor_a["id"]]))
    )["parent_id"]
    follower_fork = data_of(
        await async_client.post(USER_FOODS, headers=follower, json=_food(name))  # 撞名 → fork 既有 Public
    )
    assert follower_fork["parent_id"] == root_id
    assert follower_fork["vendors"] == [_brief(vendor_a)]

    data_of(await async_client.patch(f"{USER_FOODS}{root_id}", headers=creator, json={"vendor_ids": [vendor_b["id"]]}))

    after = data_of(await async_client.get(f"{USER_FOODS}{follower_fork['id']}", headers=follower))
    assert after["vendors"] == [_brief(vendor_a)]


async def test_create_food_given_unknown_or_inactive_vendor_will_return_business_error(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    inactive = await create_vendor(async_client, admin)
    await async_client.patch(f"{ADMIN_VENDORS}{inactive['id']}", headers=admin, json={"is_active": False})
    headers = await _user_headers(async_client, api_user_factory)

    unknown = await async_client.post(USER_FOODS, headers=headers, json=_food("無廠商", vendor_ids=[999_999_999]))
    stopped = await async_client.post(USER_FOODS, headers=headers, json=_food("停用廠商", vendor_ids=[inactive["id"]]))

    assert (unknown.status_code, stopped.status_code) == (400, 400)
    assert unknown.json()["code"] == "BIZ_RULE_VIOLATION"


async def test_create_food_given_inactive_category_will_return_business_error(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    category = await create_category(async_client, admin)
    await async_client.patch(f"{ADMIN_CATEGORIES}{category['id']}", headers=admin, json={"is_active": False})
    headers = await _user_headers(async_client, api_user_factory)

    response = await async_client.post(USER_FOODS, headers=headers, json=_food("停用分類", category_id=category["id"]))

    assert response.status_code == 400


async def test_update_food_given_vendor_ids_will_replace_whole_set_and_clear_with_empty_list(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor_a = await create_vendor(async_client, admin)
    vendor_b = await create_vendor(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(
        await async_client.post(
            USER_FOODS, headers=headers, json=_food(f"換廠商{unique_suffix()}", vendor_ids=[vendor_a["id"]])
        )
    )
    url = f"{USER_FOODS}{created['id']}"

    replaced = data_of(await async_client.patch(url, headers=headers, json={"vendor_ids": [vendor_b["id"]]}))
    cleared = data_of(await async_client.patch(url, headers=headers, json={"vendor_ids": []}))

    assert replaced["vendors"] == [_brief(vendor_b)]
    assert (cleared["vendors"], cleared["source_label"]) == ([], None)


async def test_update_food_given_explicit_null_vendor_ids_will_return_validation_error(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(await async_client.post(USER_FOODS, headers=headers, json=_food(f"空{unique_suffix()}")))

    response = await async_client.patch(f"{USER_FOODS}{created['id']}", headers=headers, json={"vendor_ids": None})

    assert response.status_code == 422


async def _updated_at(client: AsyncClient, headers: dict[str, str], food_id: int) -> str:
    return data_of(await client.get(f"{USER_FOODS}{food_id}", headers=headers))["updated_at"]


async def test_update_food_given_only_vendor_change_by_same_editor_will_still_advance_updated_at(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor_a = await create_vendor(async_client, admin)
    vendor_b = await create_vendor(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(
        await async_client.post(
            USER_FOODS, headers=headers, json=_food(f"同步{unique_suffix()}", vendor_ids=[vendor_a["id"]])
        )
    )
    before = await _updated_at(async_client, headers, created["id"])

    data_of(
        await async_client.patch(f"{USER_FOODS}{created['id']}", headers=headers, json={"vendor_ids": [vendor_b["id"]]})
    )

    assert await _updated_at(async_client, headers, created["id"]) > before


async def test_rename_vendor_and_category_given_linked_foods_will_advance_their_updated_at(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    body = _food(f"改名同步{unique_suffix()}", vendor_ids=[vendor["id"]], category_id=category["id"])
    created = data_of(await async_client.post(USER_FOODS, headers=headers, json=body))
    before = await _updated_at(async_client, headers, created["id"])

    data_of(
        await async_client.patch(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin, json={"name": f"新{vendor['name']}"})
    )
    after_vendor = await _updated_at(async_client, headers, created["id"])
    data_of(
        await async_client.patch(
            f"{ADMIN_CATEGORIES}{category['id']}", headers=admin, json={"name": f"新{category['name']}"}
        )
    )
    after_category = await _updated_at(async_client, headers, created["id"])

    assert before < after_vendor < after_category
    refreshed = data_of(await async_client.get(f"{USER_FOODS}{created['id']}", headers=headers))
    assert refreshed["vendors"][0]["name"] == f"新{vendor['name']}"
    assert refreshed["category_name"] == f"新{category['name']}"


async def test_update_food_given_deactivated_vendor_and_category_will_keep_them_and_accept_edit(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(
        await async_client.post(
            USER_FOODS,
            headers=headers,
            json=_food(f"停用後編輯{unique_suffix()}", vendor_ids=[vendor["id"]], category_id=category["id"]),
        )
    )
    await async_client.patch(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin, json={"is_active": False})
    await async_client.patch(f"{ADMIN_CATEGORIES}{category['id']}", headers=admin, json={"is_active": False})

    edited = data_of(
        await async_client.patch(
            f"{USER_FOODS}{created['id']}",
            headers=headers,
            json={"vendor_ids": [vendor["id"]], "category_id": category["id"], "calories": 120},
        )
    )

    assert (edited["vendors"], edited["category_id"], edited["calories"]) == ([_brief(vendor)], category["id"], 120)


async def test_update_food_given_newly_added_inactive_vendor_will_return_business_error(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    stopped = await create_vendor(async_client, admin)
    await async_client.patch(f"{ADMIN_VENDORS}{stopped['id']}", headers=admin, json={"is_active": False})
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(await async_client.post(USER_FOODS, headers=headers, json=_food(f"新增停用{unique_suffix()}")))

    response = await async_client.patch(
        f"{USER_FOODS}{created['id']}", headers=headers, json={"vendor_ids": [stopped["id"]]}
    )

    assert (response.status_code, response.json()["code"]) == (400, "BIZ_RULE_VIOLATION")


async def test_update_food_given_category_null_will_clear_and_allergens_will_keep_unknown_and_none_distinct(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    category = await create_category(async_client, admin)
    headers = await _user_headers(async_client, api_user_factory)
    created = data_of(
        await async_client.post(
            USER_FOODS,
            headers=headers,
            json=_food(f"過敏原{unique_suffix()}", category_id=category["id"], allergens=["milk"]),
        )
    )
    url = f"{USER_FOODS}{created['id']}"

    none_listed = data_of(await async_client.patch(url, headers=headers, json={"allergens": []}))
    unknown = data_of(await async_client.patch(url, headers=headers, json={"allergens": None}))
    cleared = data_of(await async_client.patch(url, headers=headers, json={"category_id": None}))

    assert (none_listed["allergens"], unknown["allergens"]) == ([], None)
    assert (cleared["category_id"], cleared["category_name"]) == (None, None)
