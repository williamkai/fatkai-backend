from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.integration.api.nutrition_catalog_test_support import USER_FOODS, admin_headers
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, FoodCatalogFactory

_BLOCKLIST_URL = f"{settings.API_V1_STR}/food-recommendations/blocklist"
_RECOMMEND_URL = f"{settings.API_V1_STR}/food-recommendations"
_BODY: dict[str, object] = {
    "templates": [{"slots": [{}]}],
    "nutrient_ranges": {"calories": {"min": 100, "max": 200}},
    "seed": 1,
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    return auth_headers(await async_login(async_client, credentials))


async def _recommended_ids(async_client: AsyncClient, headers: dict[str, str]) -> set[int]:
    response = await async_client.post(_RECOMMEND_URL, headers=headers, json=_BODY)
    assert response.status_code == 200
    data = response.json()["data"]
    pool_ids = {card["food_id"] for pool in data["pools"] for card in pool["items"]}
    bundle_ids = {card["food_id"] for bundle in data["bundles"] for card in bundle["items"]}
    return pool_ids | bundle_ids


async def test_blocklist_given_user_without_module_will_return_403(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_BLOCKLIST_URL, headers=headers)

    assert response.status_code == 403


async def test_blocklist_given_blocked_food_will_exclude_it_from_bundles_and_pools_for_that_user_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    other_headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    egg = await food_catalog_factory.create_food(name="冷藏白殼蛋", vendor_ids=[vendor], calories="150.0")
    onigiri = await food_catalog_factory.create_food(name="飯糰", vendor_ids=[vendor], calories="160.0")

    added = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": egg})

    assert added.status_code == 200
    assert await _recommended_ids(async_client, headers) == {onigiri}
    assert await _recommended_ids(async_client, other_headers) == {egg, onigiri}


async def test_blocklist_given_duplicate_add_will_succeed_and_list_once_with_food_info(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    egg = await food_catalog_factory.create_food(name="冷藏白殼蛋", vendor_ids=[vendor])

    first = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": egg})
    second = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": egg})
    listed = await async_client.get(_BLOCKLIST_URL, headers=headers)

    assert first.status_code == second.status_code == 200
    data = listed.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["food_id"] == egg
    assert data["items"][0]["name"] == "冷藏白殼蛋"


async def test_blocklist_given_food_soft_deleted_will_drop_it_from_list_and_total(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    egg = await food_catalog_factory.create_food(name="將被下架的蛋", vendor_ids=[vendor])
    milk = await food_catalog_factory.create_food(name="仍在架上的奶", vendor_ids=[vendor])
    await async_client.post(f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": [egg, milk]})

    deleted = await async_client.delete(f"{USER_FOODS}{egg}", headers=await admin_headers(async_client))
    listed = await async_client.get(_BLOCKLIST_URL, headers=headers)

    assert deleted.status_code == 200
    data = listed.json()["data"]
    assert data["total"] == 1
    assert [item["food_id"] for item in data["items"]] == [milk]


async def test_blocklist_given_id_beyond_int32_will_return_422_instead_of_500(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    too_big = 99_999_999_999

    added = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": too_big})
    batch = await async_client.post(f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": [too_big]})
    removed = await async_client.delete(f"{_BLOCKLIST_URL}/{too_big}", headers=headers)

    assert [added.status_code, batch.status_code, removed.status_code] == [422, 422, 422]


async def test_blocklist_given_remove_will_allow_food_back_and_missing_remove_will_return_404(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    egg = await food_catalog_factory.create_food(name="冷藏白殼蛋", vendor_ids=[vendor], calories="150.0")
    await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": egg})

    removed = await async_client.delete(f"{_BLOCKLIST_URL}/{egg}", headers=headers)
    removed_again = await async_client.delete(f"{_BLOCKLIST_URL}/{egg}", headers=headers)

    assert removed.status_code == 200
    assert removed_again.status_code == 404
    assert await _recommended_ids(async_client, headers) == {egg}


async def test_blocklist_given_private_or_missing_food_will_return_404(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    private = await food_catalog_factory.create_food(name="私人", vendor_ids=[vendor], is_public=False)

    private_response = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": private})
    missing_response = await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": 999_999_999})

    assert private_response.status_code == 404
    assert missing_response.status_code == 404


async def test_blocklist_batch_given_several_foods_will_add_new_ones_and_skip_existing(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    first = await food_catalog_factory.create_food(name="甲", vendor_ids=[vendor], calories="150.0")
    second = await food_catalog_factory.create_food(name="乙", vendor_ids=[vendor], calories="160.0")
    keep = await food_catalog_factory.create_food(name="丙", vendor_ids=[vendor], calories="170.0")
    await async_client.post(_BLOCKLIST_URL, headers=headers, json={"food_item_id": first})

    response = await async_client.post(
        f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": [first, second, second]}
    )

    assert response.status_code == 200
    assert response.json()["data"]["affected_count"] == 1  # first 已存在、second 重複只算一次
    assert await _recommended_ids(async_client, headers) == {keep}


async def test_blocklist_batch_given_one_invalid_food_will_reject_whole_batch(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    valid = await food_catalog_factory.create_food(name="甲", vendor_ids=[vendor], calories="150.0")

    response = await async_client.post(
        f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": [valid, 999_999_999]}
    )

    assert response.status_code == 404
    assert "999999999" in response.json()["message"]
    assert await _recommended_ids(async_client, headers) == {valid}  # 有效的那個也沒被寫入


async def test_blocklist_batch_given_invalid_size_will_return_422(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)

    empty = await async_client.post(f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": []})
    too_many = await async_client.post(
        f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": list(range(1, 52))}
    )

    assert empty.status_code == too_many.status_code == 422


async def test_blocklist_batch_remove_given_mixed_ids_will_remove_existing_and_skip_missing(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    first = await food_catalog_factory.create_food(name="甲", vendor_ids=[vendor], calories="150.0")
    second = await food_catalog_factory.create_food(name="乙", vendor_ids=[vendor], calories="160.0")
    await async_client.post(f"{_BLOCKLIST_URL}/batch", headers=headers, json={"food_item_ids": [first, second]})

    response = await async_client.post(
        f"{_BLOCKLIST_URL}/batch-remove", headers=headers, json={"food_item_ids": [first, 999_999_999]}
    )

    assert response.status_code == 200
    assert response.json()["data"]["affected_count"] == 1
    assert await _recommended_ids(async_client, headers) == {first}
