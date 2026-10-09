from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.integration.api.nutrition_catalog_test_support import (
    ADMIN_IMPORT,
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


def _payload(vendor: dict[str, Any], category: dict[str, Any], items: list[dict[str, Any]], **options: Any) -> dict:
    base = {
        "manufacturer": "屏榮食品",
        "category_code": category["code"],
        "serving_amount": 105,
        "serving_unit": "公克",
        "total_servings": 1,
        "calories": 174,
        "protein": 5.7,
        "fat": 3.2,
        "carbohydrates": 30.8,
        "sodium": 349,
        "allergens": ["gluten", "soy"],
        "external_image_url": "https://example.com/p.jpg",
    }
    return {"vendor_code": vendor["code"], "items": [base | item for item in items], **options}


async def test_import_given_regular_user_will_return_access_denied(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(ADMIN_IMPORT, headers=headers, json={"vendor_code": "x", "items": []})

    assert response.status_code == 403


async def test_import_given_valid_items_will_be_searchable_by_vendor_with_source_label(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    body = _payload(vendor, category, [{"vendor_product_code": "A1", "name": "匯入飯糰", "brand": "洪師父"}])

    result = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=body))

    assert (result["created"], result["failed"]) == (1, 0)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, user))
    found = data_of(await async_client.get(USER_FOODS, headers=headers, params={"keyword": vendor["name"]}))
    item = found["items"][0]
    assert (item["id"], item["name"]) == (result["items"][0]["food_item_id"], "匯入飯糰")
    assert item["vendors"] == [{"id": vendor["id"], "name": vendor["name"]}]
    assert item["category_name"] == category["name"]
    assert item["source_label"] == f"{vendor['name']}｜洪師父"
    assert item["allergens"] == ["gluten", "soy"]
    assert item["image_url"] == "https://example.com/p.jpg"


async def test_smart_search_given_bulk_import_by_same_admin_will_show_private_fork_first(
    async_client: AsyncClient,
) -> None:
    admin = await admin_headers(async_client)
    suffix = unique_suffix()
    private_body = {"name": f"{suffix}自用食物", "calories": 100, "protein": 5, "fat": 3, "carbohydrates": 15}
    private = data_of(await async_client.post(USER_FOODS, headers=admin, json=private_body))
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    body = _payload(
        vendor,
        category,
        [{"vendor_product_code": f"A{index}", "name": f"{suffix}匯入{index}"} for index in range(25)],
    )
    imported = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=body))
    assert imported["created"] == 25
    params = {"keyword": suffix, "scope": "smart", "per_page": 1}

    first = data_of(await async_client.get(USER_FOODS, headers=admin, params=params))
    assert first["total"] == 26
    assert first["items"][0]["id"] == private["id"]
    assert first["items"][0]["is_public"] is False
    second = data_of(await async_client.get(USER_FOODS, headers=admin, params=params | {"page": 2}))
    assert second["items"][0]["is_public"] is True
    assert second["items"][0]["id"] in {item["food_item_id"] for item in imported["items"]}
    mixed = data_of(await async_client.get(USER_FOODS, headers=admin, params=params | {"mine_first": "false"}))
    assert mixed["items"][0]["is_public"] is True


async def test_import_given_dry_run_will_not_create_foods(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    body = _payload(vendor, category, [{"vendor_product_code": "A1", "name": "試跑飯糰"}], dry_run=True)

    result = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=body))

    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, user))
    found = data_of(await async_client.get(USER_FOODS, headers=headers, params={"keyword": vendor["name"]}))
    assert (result["dry_run"], result["created"]) == (True, 1)
    assert found["items"] == []


async def test_import_given_one_bad_item_will_return_400_with_report_and_write_nothing(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    body = _payload(
        vendor,
        category,
        [
            {"vendor_product_code": "A1", "name": "好的"},
            {"vendor_product_code": "A2", "name": "壞的", "category_code": "missing_category"},
        ],
    )

    response = await async_client.post(ADMIN_IMPORT, headers=admin, json=body)

    assert response.status_code == 400
    report = response.json()["data"]
    assert [item["status"] for item in report["items"]] == ["created", "failed"]
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, user))
    found = data_of(await async_client.get(USER_FOODS, headers=headers, params={"keyword": vendor["name"]}))
    assert found["items"] == []


async def test_import_given_unknown_vendor_will_return_not_found(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    category = await create_category(async_client, admin)
    body = _payload({"code": "no_such_vendor"}, category, [{"vendor_product_code": "A1", "name": "x"}])

    response = await async_client.post(ADMIN_IMPORT, headers=admin, json=body)

    assert response.status_code == 404


@pytest.mark.parametrize(
    "bad_item",
    [
        {"external_image_url": "http://insecure.example.com/p.jpg"},
        {"allergens": ["not_an_allergen"]},
        {"calories": -1},
    ],
)
async def test_import_given_invalid_item_fields_will_return_validation_error(
    async_client: AsyncClient, bad_item: dict[str, Any]
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    body = _payload(vendor, category, [{"vendor_product_code": "A1", "name": "x"} | bad_item])

    response = await async_client.post(ADMIN_IMPORT, headers=admin, json=body)

    assert response.status_code == 422


async def test_import_given_more_than_500_items_will_return_validation_error(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    items = [{"vendor_product_code": f"C{i}", "name": f"商品{i}"} for i in range(501)]

    response = await async_client.post(ADMIN_IMPORT, headers=admin, json=_payload(vendor, category, items))

    assert response.status_code == 422


async def test_import_given_link_to_existing_food_will_make_it_available_at_both_vendors(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    first_vendor = await create_vendor(async_client, admin)
    second_vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    name = f"兩家都有{unique_suffix()}"
    first = _payload(first_vendor, category, [{"vendor_product_code": "S1", "name": name, "brand": "統一"}])
    food_id = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=first))["items"][0]["food_item_id"]
    link = _payload(
        second_vendor, category, [{"vendor_product_code": "Q9", "name": "7-11 叫法", "link_to_food_item_id": food_id}]
    )

    result = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=link))

    assert (result["linked"], result["created"]) == (1, 0)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, user))
    found = data_of(await async_client.get(USER_FOODS, headers=headers, params={"keyword": name}))
    item = found["items"][0]
    assert item["id"] == food_id
    assert {vendor["id"] for vendor in item["vendors"]} == {first_vendor["id"], second_vendor["id"]}
    assert item["source_label"].endswith("｜統一")


async def test_import_given_deleted_imported_food_will_allow_reimporting_the_same_vendor_code(
    async_client: AsyncClient,
) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)
    category = await create_category(async_client, admin)
    payload = _payload(vendor, category, [{"vendor_product_code": "DEL1", "name": f"會被刪除{unique_suffix()}"}])
    first = data_of(await async_client.post(ADMIN_IMPORT, headers=admin, json=payload))
    food_id = first["items"][0]["food_item_id"]
    deleted = await async_client.delete(f"{USER_FOODS}{food_id}", headers=admin)

    again = await async_client.post(ADMIN_IMPORT, headers=admin, json=payload)

    assert deleted.status_code == 200
    assert again.status_code == 200
    result = data_of(again)
    assert (result["created"], result["failed"]) == (1, 0)
    assert result["items"][0]["food_item_id"] != food_id
