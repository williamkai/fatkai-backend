from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_URL = f"{settings.API_V1_STR}/food-recommendations"
_MODULES = f"{settings.API_V1_STR}/admin/modules/"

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

    response = await async_client.post(_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 FOOD_RECOMMENDATION 模組的權限"


async def test_recommend_given_only_recommendation_module_will_return_fixed_empty_result(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == {"bundles": [], "pools": [], "warnings": []}


async def test_recommend_given_too_many_requests_will_return_429(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))
    limit = settings.RATE_LIMIT.food_recommendation_times

    responses = [await async_client.post(_URL, headers=headers) for _ in range(limit + 1)]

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
    blocked = await async_client.post(_URL, headers=user_headers)
    await async_client.patch(f"{_MODULES}{module['id']}", headers=admin_headers, json={"is_active": True})
    restored = await async_client.post(_URL, headers=user_headers)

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
