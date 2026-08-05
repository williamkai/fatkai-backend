from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/finance/category-defaults/"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_list_category_defaults_given_user_without_finance_module_will_still_return_system_categories(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """這支端點存在的核心價值：Local-Only 強制模式（沒有 FINANCE 權限）的裝置也要能讀到系統預設分類。"""
    credentials = await api_user_factory.create()  # 刻意不給任何模組權限
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_BASE, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    items = body["data"]
    assert isinstance(items, list)
    assert len(items) >= 18
    assert all(item["is_system"] is True for item in items)
    names = {item["name"] for item in items}
    assert "餐飲" in names
    assert "薪資收入" in names
    # 系統分類不受任何使用者擁有，前端會拿 icon/color 直接種子本機分類表。
    sample = next(item for item in items if item["name"] == "餐飲")
    assert sample["icon"] == "🍜"
    assert sample["color"] == "#FF7043"


async def test_list_category_defaults_given_unauthenticated_will_return_401(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get(_BASE)

    assert response.status_code == 401


async def test_list_category_defaults_given_user_with_finance_module_will_also_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """有 FINANCE 權限的使用者一樣能打到，這支端點不因為有無模組而改變行為。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FINANCE}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_BASE, headers=headers)

    assert response.status_code == 200
    assert len(response.json()["data"]) >= 18
