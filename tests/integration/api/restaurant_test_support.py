"""餐廳 API 測試共用的路徑、登入與請求輔助。"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient, Response

from app.core.config import settings
from tests.support.api_client import async_cookie_login, auth_headers

ADMIN_MENU_ITEMS = f"{settings.API_V1_STR}/admin/restaurant/menu-items/"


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


def menu_item_payload(**overrides: Any) -> dict[str, Any]:
    """合法的新增請求；以 overrides 只改測試關心的欄位。"""
    payload: dict[str, Any] = {
        "name": "雞腿便當",
        "description": "附三樣配菜",
        "price": 120,
        "calories": 650.5,
        "protein": 32.25,
        "fat": 20.5,
        "carbohydrates": 80.75,
        "sodium": 900,
    }
    return payload | overrides


async def create_menu_item(client: AsyncClient, headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    return data_of(await client.post(ADMIN_MENU_ITEMS, headers=headers, json=menu_item_payload(**overrides)))
