"""食物廠商／分類／匯入 API 測試共用的登入與請求輔助。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from httpx import AsyncClient, Response

from app.core.config import settings
from tests.support.api_client import async_cookie_login, auth_headers

ADMIN_VENDORS = f"{settings.API_V1_STR}/admin/food-vendors/"
ADMIN_CATEGORIES = f"{settings.API_V1_STR}/admin/food-categories/"
ADMIN_IMPORT = f"{settings.API_V1_STR}/admin/food-items/import"
USER_VENDORS = f"{settings.API_V1_STR}/food-vendors/"
USER_CATEGORIES = f"{settings.API_V1_STR}/food-categories/"
USER_FOODS = f"{settings.API_V1_STR}/food-items/"


async def admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return auth_headers(token)


def data_of(response: Response, status_code: int = 200) -> Any:
    assert response.status_code == status_code, response.text
    return response.json()["data"]


def unique_suffix() -> str:
    return uuid4().hex[:8]


async def create_vendor(client: AsyncClient, headers: dict[str, str], *, name: str | None = None) -> dict[str, Any]:
    suffix = unique_suffix()
    payload = {"code": f"v_{suffix}", "name": name or f"測試廠商{suffix}", "channel": "convenience_store"}
    return data_of(await client.post(ADMIN_VENDORS, headers=headers, json=payload))


async def create_category(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    suffix = unique_suffix()
    payload = {"code": f"c_{suffix}", "name": f"測試分類{suffix}"}
    return data_of(await client.post(ADMIN_CATEGORIES, headers=headers, json=payload))
