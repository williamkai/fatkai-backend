from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/food-items"
_FOOD_NAME = "交易式雞胸肉"
_INITIAL_DESCRIPTION = "低脂高蛋白"
_UPDATED_DESCRIPTION = "舒肥低脂高蛋白"
_LIST_PARAMS = {"scope": "mine", "keyword": _FOOD_NAME, "sort_by": "created_at", "order": "asc"}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_food_items_given_user_without_food_library_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 FOOD_LIB 模組的權限",
        "data": None,
    }


async def test_food_item_lifecycle_given_user_with_food_library_module_will_persist_crud_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_food_item_list_is_empty(async_client, headers)
    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)
    food_id = created["id"]
    await _assert_food_item_is_listed(async_client, headers, food_id, credentials.user_id)
    await _assert_food_item_detail(async_client, headers, food_id, credentials.user_id, 165.0, _INITIAL_DESCRIPTION)
    await _update_food_item(async_client, headers, food_id, credentials.user_id)
    await _assert_food_item_detail(async_client, headers, food_id, credentials.user_id, 160.0, _UPDATED_DESCRIPTION)
    await _delete_food_item(async_client, headers, food_id)
    await _assert_food_item_is_missing(async_client, headers, food_id)
    await _assert_food_item_list_is_empty(async_client, headers)


async def _assert_food_item_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    assert _success_data(response) == {
        "items": [],
        "total": 0,
        "page": 1,
        "per_page": 20,
        "total_pages": 0,
    }


async def _create_food_item(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    creator_id: int,
) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "name": _FOOD_NAME,
            "brand": "新鮮",
            "description": _INITIAL_DESCRIPTION,
            "serving_amount": 100.0,
            "serving_unit": "g",
            "total_servings": 2.0,
            "calories": 165.0,
            "protein": 31.0,
            "fat": 3.6,
            "carbohydrates": 0.0,
            "sodium": 74.0,
            "sugar": 0.0,
            "fiber": 0.0,
            "saturated_fat": 1.0,
            "trans_fat": 0.0,
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    assert data == _food_item_contract(data["id"], creator_id, 165.0, _INITIAL_DESCRIPTION)
    return data


async def _assert_food_item_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    creator_id: int,
) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    assert _success_data(response) == {
        "items": [_food_item_contract(food_id, creator_id, 165.0, _INITIAL_DESCRIPTION)],
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }


async def _assert_food_item_detail(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    creator_id: int,
    calories: float,
    description: str,
) -> None:
    response = await client.get(f"{_BASE}/{food_id}", headers=headers)
    assert _success_data(response) == _food_item_contract(food_id, creator_id, calories, description)


async def _update_food_item(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    creator_id: int,
) -> None:
    response = await client.patch(
        f"{_BASE}/{food_id}",
        headers=headers,
        json={"calories": 160.0, "description": _UPDATED_DESCRIPTION},
    )
    assert _success_data(response) == _food_item_contract(food_id, creator_id, 160.0, _UPDATED_DESCRIPTION)


async def _delete_food_item(client: AsyncClient, headers: dict[str, str], food_id: int) -> None:
    response = await client.delete(f"{_BASE}/{food_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_food_item_is_missing(client: AsyncClient, headers: dict[str, str], food_id: int) -> None:
    response = await client.get(f"{_BASE}/{food_id}", headers=headers)
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到該食物項目",
        "data": None,
    }


def _food_item_contract(
    food_id: int,
    creator_id: int,
    calories: float,
    description: str,
) -> dict[str, Any]:
    return {
        "id": food_id,
        "name": _FOOD_NAME,
        "brand": "新鮮",
        "description": description,
        "serving_amount": 100.0,
        "serving_unit": "g",
        "total_servings": 2.0,
        "calories": calories,
        "protein": 31.0,
        "fat": 3.6,
        "carbohydrates": 0.0,
        "saturated_fat": 1.0,
        "trans_fat": 0.0,
        "sugar": 0.0,
        "fiber": 0.0,
        "sodium": 74.0,
        "is_public": True,
        "creator_id": creator_id,
        "parent_id": None,
        "image_url": None,
        "display_title": "新鮮 交易式雞胸肉",
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    data = body.get("data")
    assert isinstance(data, dict)
    assert body == {"result": True, "code": "SUCCESS", "message": "Success", "data": data}
    return data
