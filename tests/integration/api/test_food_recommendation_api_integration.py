from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_URL = f"{settings.API_V1_STR}/food-recommendations"
_MODULES = f"{settings.API_V1_STR}/admin/modules/"
_BODY: dict[str, object] = {
    "nutrient_ranges": {"calories": {"min": 400, "max": 700}, "protein": {"min": 30}},
    "templates": [{"slots": [{}, {"category_ids": [1]}]}],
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


async def test_recommend_given_only_recommendation_module_will_return_fake_result_with_full_structure(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json=_BODY)

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"seed", "bundles", "pools", "warnings"}
    assert isinstance(data["seed"], int)
    bundle = data["bundles"][0]
    assert set(bundle) == {"template_index", "items", "totals"}
    assert set(bundle["totals"]) == {"calories", "protein", "fat", "carbohydrates"}
    card = bundle["items"][0]
    assert set(card) == {
        "food_id",
        "name",
        "source_label",
        "image_url",
        "category_id",
        "category_name",
        "allergens",
        "serving_amount",
        "serving_unit",
        "total_servings",
        "package_nutrition",
        "serving_nutrition",
    }
    pool = data["pools"][0]
    assert set(pool) == {"template_index", "slot_index", "items"}
    assert pool["items"][0].keys() == card.keys()
    assert data["warnings"]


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
