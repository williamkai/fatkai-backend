from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.integration.api.nutrition_catalog_test_support import (
    ADMIN_CATEGORIES,
    ADMIN_VENDORS,
    USER_CATEGORIES,
    USER_VENDORS,
    admin_headers,
    create_category,
    create_vendor,
    data_of,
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


@pytest.mark.parametrize("url", [ADMIN_VENDORS, ADMIN_CATEGORIES])
async def test_list_admin_catalog_given_regular_user_will_return_access_denied(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, url: str
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(url, headers=headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_vendor_lifecycle_given_admin_will_create_update_hide_and_delete(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, user))
    vendor = await create_vendor(async_client, admin)
    assert (vendor["is_active"], vendor["channel_label"]) == (True, "超商")

    listed = data_of(await async_client.get(USER_VENDORS, headers=user_headers))
    assert vendor["id"] in {item["id"] for item in listed}

    patched = data_of(
        await async_client.patch(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin, json={"is_active": False})
    )
    assert patched["is_active"] is False
    hidden = data_of(await async_client.get(USER_VENDORS, headers=user_headers))
    assert vendor["id"] not in {item["id"] for item in hidden}
    admin_view = data_of(await async_client.get(ADMIN_VENDORS, headers=admin))
    assert vendor["id"] in {item["id"] for item in admin_view}

    assert data_of(await async_client.delete(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin)) is True
    gone = await async_client.patch(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin, json={"name": "不存在"})
    assert gone.status_code == 404


async def test_create_vendor_given_duplicate_code_will_return_conflict(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)

    response = await async_client.post(
        ADMIN_VENDORS,
        headers=admin,
        json={"code": vendor["code"], "name": "另一個名字", "channel": "other"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"


async def test_create_vendor_given_invalid_code_or_channel_will_return_validation_error(
    async_client: AsyncClient,
) -> None:
    admin = await admin_headers(async_client)

    bad_code = await async_client.post(
        ADMIN_VENDORS, headers=admin, json={"code": "Bad Code", "name": "x", "channel": "other"}
    )
    bad_channel = await async_client.post(
        ADMIN_VENDORS, headers=admin, json={"code": "good_code", "name": "x", "channel": "moon"}
    )

    assert (bad_code.status_code, bad_channel.status_code) == (422, 422)


async def test_update_vendor_given_explicit_null_name_will_return_validation_error(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    vendor = await create_vendor(async_client, admin)

    response = await async_client.patch(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin, json={"name": None})

    assert response.status_code == 422


async def test_category_lifecycle_given_admin_will_create_and_hide_inactive(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, user))
    category = await create_category(async_client, admin)

    await async_client.patch(f"{ADMIN_CATEGORIES}{category['id']}", headers=admin, json={"is_active": False})

    visible = data_of(await async_client.get(USER_CATEGORIES, headers=user_headers))
    assert category["id"] not in {item["id"] for item in visible}


async def test_delete_vendor_given_in_use_will_return_conflict_and_keep_vendor(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    admin = await admin_headers(async_client)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    user_headers = auth_headers(await async_login(async_client, user))
    vendor = await create_vendor(async_client, admin)
    created = await async_client.post(
        "/v1/food-items/",
        headers=user_headers,
        json={
            "name": f"用到廠商的食物{vendor['code']}",
            "vendor_ids": [vendor["id"]],
            "calories": 1,
            "protein": 1,
            "fat": 1,
            "carbohydrates": 1,
        },
    )
    data_of(created)

    response = await async_client.delete(f"{ADMIN_VENDORS}{vendor['id']}", headers=admin)

    assert response.status_code == 409
    assert "改為停用" in response.json()["message"]
