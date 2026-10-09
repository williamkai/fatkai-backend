from __future__ import annotations

from typing import Any, cast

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

_ADMIN_FOODS = "/v1/admin/food-items"
_EXTERNAL_URL = "https://example.com/vendor.jpg"


async def _import_items(client: AsyncClient, headers: dict[str, str], item: dict[str, Any], **options: Any) -> int:
    body = {"vendor_code": item.pop("_vendor"), "items": [item], **options}
    result = data_of(await client.post(ADMIN_IMPORT, headers=headers, json=body))
    return cast(int, result["items"][0]["food_item_id"])


async def _import_public_food_without_image(client: AsyncClient, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
    """匯入無外部圖片的 Public 食物；回傳 (food_id, 之後 update 重匯入用的項目模板)。"""
    vendor = await create_vendor(client, headers)
    category = await create_category(client, headers)
    item: dict[str, Any] = {
        "_vendor": vendor["code"],
        "vendor_product_code": unique_suffix(),
        "name": "外部圖同步食物",
        "brand": "測試",
        "manufacturer": "測試廠",
        "category_code": category["code"],
        "serving_amount": 100,
        "serving_unit": "公克",
        "total_servings": 1,
        "calories": 100,
        "protein": 1,
        "fat": 1,
        "carbohydrates": 1,
    }
    food_id = await _import_items(client, headers, dict(item))
    return food_id, item


async def _add_external_url_after_fork(
    client: AsyncClient, headers: dict[str, str], factory: ApiUserFactory
) -> tuple[int, int, dict[str, str]]:
    """Fork 建立後才讓 Public 食物取得外部圖片網址（不連動 Fork）；回傳 (food_id, fork_id, 使用者 headers)。"""
    food_id, item = await _import_public_food_without_image(client, headers)
    fork_id, user_headers = await _create_fork(client, factory, food_id)
    await _import_items(
        client, headers, item | {"external_image_url": _EXTERNAL_URL}, on_existing="update", include_edited=True
    )
    return food_id, fork_id, user_headers


async def _create_fork(client: AsyncClient, factory: ApiUserFactory, food_id: int) -> tuple[int, dict[str, str]]:
    credentials = await factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(client, credentials))
    log = data_of(
        await client.post(
            "/v1/diet-logs/",
            headers=headers,
            json={"food_item_id": food_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )
    return cast(int, log["food_item_id"]), headers


async def test_sync_food_image_given_public_external_url_only_will_fill_empty_fork(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    food_id, fork_id, user_headers = await _add_external_url_after_fork(async_client, admin, api_user_factory)

    before = data_of(await async_client.get(f"{USER_FOODS}{fork_id}", headers=user_headers))
    assert before["image_url"] is None

    response = await async_client.post(f"{_ADMIN_FOODS}/{food_id}/image/sync-forks", headers=admin)

    assert data_of(response)["updated_count"] >= 1
    fork = data_of(await async_client.get(f"{USER_FOODS}{fork_id}", headers=user_headers))
    assert fork["image_url"] == _EXTERNAL_URL


async def test_bulk_sync_food_image_given_public_external_url_will_fill_empty_fork(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    food_id, fork_id, user_headers = await _add_external_url_after_fork(async_client, admin, api_user_factory)
    bulk_path = f"{_ADMIN_FOODS}/image/sync-forks"

    preview = data_of(await async_client.post(bulk_path, headers=admin, params={"dry_run": True}))
    applied = data_of(await async_client.post(bulk_path, headers=admin))

    assert preview["external_image_count"] >= 1
    assert applied["updated_count"] == preview["updated_count"]
    fork = data_of(await async_client.get(f"{USER_FOODS}{fork_id}", headers=user_headers))
    assert fork["image_url"] == _EXTERNAL_URL
