"""GET /v1/sync/status：Admin 取完整支援模組、一般使用者依 active_modules 過濾。"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_STATUS = "/v1/sync/status"
_SUPPORTED = {
    ModuleCode.BODY_METRIC.value,
    ModuleCode.FOOD_LIB.value,
    ModuleCode.EXERCISE_LIB.value,
    ModuleCode.DIET_LOG.value,
    ModuleCode.WORKOUT_LOG.value,
    ModuleCode.FINANCE.value,
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _modules(client: AsyncClient, headers: dict[str, str]) -> set[str]:
    response = await client.get(_STATUS, headers=headers)
    assert response.status_code == 200, response.text
    return {item["module"] for item in response.json()["data"]["modules"]}


async def test_sync_status_given_admin_without_module_grants_will_return_all_supported_modules(
    async_client: AsyncClient,
) -> None:
    token = await async_cookie_login(
        async_client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    async_client.cookies.clear()

    assert await _modules(async_client, auth_headers(token)) == _SUPPORTED


async def test_sync_status_given_regular_user_without_grants_will_return_empty_modules(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))

    assert await _modules(async_client, headers) == set()


async def test_sync_status_given_regular_user_with_subset_will_return_only_granted_modules(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.FINANCE}))
    headers = auth_headers(await async_login(async_client, credentials))

    assert await _modules(async_client, headers) == {ModuleCode.FOOD_LIB.value, ModuleCode.FINANCE.value}
