from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory, FoodCatalogFactory

_URL = f"{settings.API_V1_STR}/food-recommendations"
_MODULES = f"{settings.API_V1_STR}/admin/modules/"
_BODY: dict[str, object] = {
    "nutrient_ranges": {"calories": {"min": 400, "max": 700}, "protein": {"min": 30}},
    "templates": [{"slots": [{}]}],
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_recommend_given_user_without_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json=_BODY)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 FOOD_RECOMMENDATION 模組的權限"


async def _headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    return auth_headers(await async_login(async_client, credentials))


async def test_recommend_given_real_catalog_will_return_in_range_bundle_with_package_values(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    stale_vendor = await food_catalog_factory.create_vendor(is_active=False)
    best = await food_catalog_factory.create_food(
        name="最佳", vendor_ids=[vendor], calories="100.0", protein="10.00", total_servings="1.50"
    )  # 整包 150.0 kcal、15.00 g
    await food_catalog_factory.create_food(name="次佳", vendor_ids=[vendor], calories="180.0", protein="10.00")
    await food_catalog_factory.create_food(name="較差", vendor_ids=[vendor], calories="199.0", protein="10.00")
    over = await food_catalog_factory.create_food(name="超標", vendor_ids=[vendor], calories="300.0", protein="10.00")
    no_vendor = await food_catalog_factory.create_food(name="停用廠商", vendor_ids=[stale_vendor], calories="150.0")
    private = await food_catalog_factory.create_food(
        name="私人", vendor_ids=[vendor], calories="150.0", is_public=False
    )
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"min": 100, "max": 200}}, "seed": 1}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"seed", "bundles", "pools", "warnings"}
    assert data["pools"] == []
    assert len(data["bundles"]) == 1  # 3 個合格 → 帶寬 1
    bundle = data["bundles"][0]
    assert set(bundle) == {"template_index", "items", "totals"}
    card = bundle["items"][0]
    assert card["food_id"] == best
    assert {over, no_vendor, private}.isdisjoint({card["food_id"]})
    assert card["package_nutrition"]["calories"] == 150.0
    assert card["package_nutrition"]["protein"] == 15.0
    assert card["serving_nutrition"]["calories"] == 100.0
    assert card["total_servings"] == 1.5
    assert bundle["totals"] == card["package_nutrition"]
    assert 100 <= bundle["totals"]["calories"] <= 200
    assert data["warnings"] and "1 組" in data["warnings"][0]


async def test_recommend_given_no_food_in_range_will_return_empty_bundles_with_warning(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    await food_catalog_factory.create_food(name="太低", vendor_ids=[vendor], calories="10.0")
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"min": 500}}}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    assert response.json()["data"]["bundles"] == []
    assert response.json()["data"]["warnings"]


async def test_recommend_given_omitted_seed_will_reproduce_same_bundles_with_returned_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(20):
        await food_catalog_factory.create_food(name=f"批量{index}", vendor_ids=[vendor], calories=f"{100 + index}.0")
    body: dict[str, object] = {"templates": [{"slots": [{}]}], "bundle_count": 2}

    first = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    replay = (await async_client.post(_URL, headers=headers, json={**body, "seed": first["seed"]})).json()["data"]

    assert len(first["bundles"]) == 2
    assert replay["seed"] == first["seed"]
    assert replay["bundles"] == first["bundles"]


@pytest.mark.parametrize(
    "body",
    [
        {"templates": [{"slots": [{}]}, {"slots": [{}]}]},
        {"templates": [{"slots": [{}, {}]}]},
        {"templates": [{"slots": [{"category_ids": [1]}]}]},
        {"templates": [{"slots": [{}]}], "filters": {"exclude_allergens": ["peanut"]}},
    ],
)
async def test_recommend_given_unsupported_shape_will_return_422_not_ignore(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body: dict[str, object],
) -> None:
    headers = await _headers(async_client, api_user_factory)

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 422
    assert response.json()["code"] == "REQUEST_NOT_SUPPORTED"


async def test_recommend_given_too_many_requests_will_return_429(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))
    limit = settings.RATE_LIMIT.food_recommendation_times

    responses = [await async_client.post(_URL, headers=headers, json=_BODY) for _ in range(limit + 1)]

    assert [response.status_code for response in responses[:limit]] == [200] * limit
    assert responses[-1].status_code == 429
    assert responses[-1].json()["code"] == "RATE_LIMIT_EXCEEDED"


async def test_recommend_given_module_globally_disabled_will_return_503_until_reenabled(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = auth_headers(
        await async_cookie_login(
            async_client,
            username=settings.PROJECT.init_admin.username,
            password=settings.PROJECT.init_admin.password.get_secret_value(),
        )
    )
    modules = (await async_client.get(_MODULES, headers=admin_headers)).json()["data"]
    module = next(item for item in modules if item["code"] == ModuleCode.FOOD_RECOMMENDATION.value)

    await async_client.patch(f"{_MODULES}{module['id']}", headers=admin_headers, json={"is_active": False})
    blocked = await async_client.post(_URL, headers=user_headers, json=_BODY)
    await async_client.patch(f"{_MODULES}{module['id']}", headers=admin_headers, json={"is_active": True})
    restored = await async_client.post(_URL, headers=user_headers, json=_BODY)

    assert blocked.status_code == 503
    assert blocked.json()["code"] == "MODULE_UNAVAILABLE"
    assert restored.status_code == 200


async def test_module_catalog_given_bootstrap_will_contain_food_recommendation_without_admin_role(
    async_client: AsyncClient,
) -> None:
    admin_headers = auth_headers(
        await async_cookie_login(
            async_client,
            username=settings.PROJECT.init_admin.username,
            password=settings.PROJECT.init_admin.password.get_secret_value(),
        )
    )

    modules = (await async_client.get(_MODULES, headers=admin_headers)).json()["data"]

    codes = {item["code"] for item in modules}
    assert ModuleCode.FOOD_RECOMMENDATION.value in codes


async def test_recommend_given_omitted_seed_will_return_generated_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json={"templates": [{"slots": [{}]}]})

    assert response.status_code == 200
    assert response.json()["data"]["seed"] >= 0


async def test_recommend_given_seed_will_echo_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json={**_BODY, "seed": 12345})

    assert response.json()["data"]["seed"] == 12345


@pytest.mark.parametrize(
    "body",
    [
        None,
        {"templates": []},
        {"templates": [{"slots": [{}] * 4}]},
        {"templates": [{"slots": [{}]}] * 4},
        {"templates": [{"slots": [{}]}], "nutrient_ranges": {"fat": {"min": 10, "max": 5}}},
        {"templates": [{"slots": [{}]}], "bundle_count": 11},
        {"templates": [{"slots": [{}]}], "pool_size": 51},
    ],
)
async def test_recommend_given_invalid_request_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body: dict[str, object] | None,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 422
