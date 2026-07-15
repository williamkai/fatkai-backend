from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/exercises"
_EXERCISE_NAME = "交易式槓鈴臥推"
_LIST_PARAMS = {"scope": "mine", "keyword": _EXERCISE_NAME, "sort_by": "name", "order": "asc"}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_exercises_given_user_without_exercise_library_module_will_return_access_denied(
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
        "message": "您沒有 EXERCISE_LIB 模組的權限",
        "data": None,
    }


async def test_exercise_lifecycle_given_user_with_exercise_library_module_will_create_update_and_delete_exercise(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_exercise_list_is_empty(async_client, headers)
    created = await _create_exercise(async_client, headers, creator_id=credentials.user_id)
    exercise_id = created["id"]
    await _assert_exercise_is_listed(async_client, headers, exercise_id, credentials.user_id)
    await _assert_exercise_detail(async_client, headers, exercise_id, credentials.user_id, "基礎胸部訓練")
    await _update_exercise(async_client, headers, exercise_id, credentials.user_id)
    await _assert_exercise_detail(async_client, headers, exercise_id, credentials.user_id, "更新後的動作說明")
    await _delete_exercise(async_client, headers, exercise_id)
    await _assert_exercise_is_missing(async_client, headers, exercise_id)
    await _assert_exercise_list_is_empty(async_client, headers)


async def _assert_exercise_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS))
    assert data == {"items": [], "total": 0, "page": 1, "per_page": 20, "total_pages": 0}


async def _create_exercise(client: AsyncClient, headers: dict[str, str], *, creator_id: int) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "name": _EXERCISE_NAME,
            "part": "胸",
            "exercise_type": "槓鈴",
            "description": "基礎胸部訓練",
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    _assert_exercise_contract(data, exercise_id=data["id"], creator_id=creator_id, description="基礎胸部訓練")
    return data


async def _assert_exercise_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS))
    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }
    assert len(data["items"]) == 1
    _assert_exercise_contract(
        data["items"][0],
        exercise_id=exercise_id,
        creator_id=creator_id,
        description="基礎胸部訓練",
    )


async def _assert_exercise_detail(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
    description: str,
) -> None:
    response = await client.get(f"{_BASE}/{exercise_id}", headers=headers)
    _assert_exercise_contract(
        _success_data(response),
        exercise_id=exercise_id,
        creator_id=creator_id,
        description=description,
    )


async def _update_exercise(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
) -> None:
    response = await client.patch(
        f"{_BASE}/{exercise_id}",
        headers=headers,
        json={"description": "更新後的動作說明"},
    )
    _assert_exercise_contract(
        _success_data(response),
        exercise_id=exercise_id,
        creator_id=creator_id,
        description="更新後的動作說明",
    )


async def _delete_exercise(client: AsyncClient, headers: dict[str, str], exercise_id: int) -> None:
    response = await client.delete(f"{_BASE}/{exercise_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_exercise_is_missing(client: AsyncClient, headers: dict[str, str], exercise_id: int) -> None:
    response = await client.get(f"{_BASE}/{exercise_id}", headers=headers)
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到該動作項目",
        "data": None,
    }


def _assert_exercise_contract(
    data: dict[str, Any],
    *,
    exercise_id: int,
    creator_id: int,
    description: str,
) -> None:
    assert data == {
        "id": exercise_id,
        "name": _EXERCISE_NAME,
        "part": "胸",
        "exercise_type": "槓鈴",
        "description": description,
        "is_public": True,
        "creator_id": creator_id,
        "parent_id": None,
        "image_url": None,
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]
