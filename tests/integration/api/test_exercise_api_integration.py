from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/exercises"
_EXERCISE_NAME = "交易式槓鈴臥推"
_LIST_PARAMS = {"scope": "all", "keyword": _EXERCISE_NAME, "sort_by": "name", "order": "asc"}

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


async def test_update_exercise_given_null_fields_will_reject_name_and_clear_nullable(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    exercise = await _create_exercise(async_client, headers, creator_id=credentials.user_id)

    rejected = await async_client.patch(f"{_BASE}/{exercise['id']}", headers=headers, json={"name": None})
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "VALIDATION_ERROR"

    cleared = _success_data(
        await async_client.patch(
            f"{_BASE}/{exercise['id']}",
            headers=headers,
            json={"part": None, "exercise_type": None, "description": None},
        )
    )
    assert cleared["name"] == _EXERCISE_NAME
    assert (cleared["part"], cleared["exercise_type"], cleared["description"]) == (None, None, None)


async def test_update_exercise_given_duplicate_root_key_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    first = await _create_collision_exercise(async_client, headers, name="Exercise PATCH碰撞甲")
    second = await _create_collision_exercise(async_client, headers, name="Exercise PATCH碰撞乙")

    response = await async_client.patch(
        f"{_BASE}/{second['id']}",
        headers=headers,
        json={"name": first["name"]},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    rows = [
        _success_data(await async_client.get(f"{_BASE}/{exercise_id}", headers=headers))
        for exercise_id in (first["id"], second["id"])
    ]
    assert [row["name"] for row in rows] == ["Exercise PATCH碰撞甲", "Exercise PATCH碰撞乙"]


async def test_exercise_search_scope_given_public_and_private_fork_will_match_canonical_sets(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    own_public_id = await _create_scope_exercise(async_client, owner_headers, "Scope契約動作自建")
    source_id = await _create_scope_exercise(async_client, other_headers, "Scope契約動作來源")
    workout = _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=owner_headers,
            json={
                "title": "Scope契約訓練",
                "start_time": "2026-07-19T12:00:00+08:00",
                "sets": [{"exercise_id": source_id, "reps": 10}],
            },
        )
    )
    fork_id = workout["sets"][0]["exercise_id"]

    all_ids = await _search_exercise_scope(async_client, owner_headers, "all")
    mine_ids = await _search_exercise_scope(async_client, owner_headers, "mine")
    smart_ids = await _search_exercise_scope(async_client, owner_headers, "smart")
    omitted_ids = await _search_exercise_scope(async_client, owner_headers, None)

    assert all_ids == omitted_ids == {own_public_id, source_id}
    assert mine_ids == {fork_id}
    assert smart_ids == {own_public_id, fork_id}


async def test_catalog_search_openapi_will_document_runtime_scope_and_exercise_sort(async_client: AsyncClient) -> None:
    paths = (await async_client.get("/openapi.json")).json()["paths"]
    food_description = paths["/v1/food-items/"]["get"]["description"]
    exercise_description = paths["/v1/exercises/"]["get"]["description"]

    assert "`all` (預設)" in food_description and "`mine`" in food_description
    assert "`all` (預設)" in exercise_description and "`mine`" in exercise_description
    assert "`exercise_type`" in exercise_description
    assert "`type` (動作類型)" not in exercise_description
    assert "409" in paths["/v1/exercises/{exercise_id}"]["patch"]["responses"]


async def _create_collision_exercise(client: AsyncClient, headers: dict[str, str], name: str) -> dict[str, Any]:
    return _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "part": "碰撞部位", "exercise_type": "碰撞類型"},
        )
    )


async def _create_scope_exercise(client: AsyncClient, headers: dict[str, str], name: str) -> int:
    data = _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "part": "Scope部位", "exercise_type": "Scope類型"},
        )
    )
    exercise_id = data["id"]
    assert isinstance(exercise_id, int)
    return exercise_id


async def _search_exercise_scope(client: AsyncClient, headers: dict[str, str], scope: str | None) -> set[int]:
    params = {"keyword": "Scope契約動作", "sort_by": "exercise_type", "order": "asc"}
    if scope is not None:
        params["scope"] = scope
    data = _success_data(await client.get(_BASE + "/", headers=headers, params=params))
    return {item["id"] for item in data["items"]}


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
