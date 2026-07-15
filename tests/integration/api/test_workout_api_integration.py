from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import WORKOUT_SETS_MAX_PER_SESSION, ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/workout-logs"
_START_TIME = "2026-06-15T01:00:00+00:00"
_END_TIME = "2026-06-15T02:00:00+00:00"
_START_TIME_RESPONSE = "2026-06-15T01:00:00Z"
_END_TIME_RESPONSE = "2026-06-15T02:00:00Z"
_TITLE = "固定早晨訓練"
_UPDATED_TITLE = "固定上肢訓練"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_workout_logs_given_user_without_workout_log_module_will_return_access_denied(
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
        "message": "您沒有 WORKOUT_LOG 模組的權限",
        "data": None,
    }


async def test_workout_log_lifecycle_given_user_with_workout_log_module_will_persist_crud_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_workout_log_list_is_empty(async_client, headers)
    created = await _create_workout_log(async_client, headers, credentials.user_id)
    session_id = created["id"]
    await _assert_workout_log_is_listed(async_client, headers, session_id, credentials.user_id)
    await _assert_workout_log_detail(async_client, headers, session_id, credentials.user_id, updated=False)
    await _update_workout_log(async_client, headers, session_id, credentials.user_id)
    await _assert_workout_log_detail(async_client, headers, session_id, credentials.user_id, updated=True)
    await _delete_workout_log(async_client, headers, session_id)
    await _assert_workout_log_is_missing(async_client, headers, session_id)
    await _assert_workout_log_list_is_empty(async_client, headers)


async def test_create_workout_log_given_sets_exceed_limit_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    token = await async_login(async_client, credentials)
    sets = [{"exercise_id": 1, "reps": 10, "weight": 50.0} for _ in range(WORKOUT_SETS_MAX_PER_SESSION + 1)]

    response = await async_client.post(
        _BASE + "/",
        headers=auth_headers(token),
        json={"title": "過多組數", "start_time": _START_TIME, "sets": sets},
    )

    assert response.status_code == 422
    body = response.json()
    message = (
        f"List should have at most {WORKOUT_SETS_MAX_PER_SESSION} items after validation, "
        f"not {WORKOUT_SETS_MAX_PER_SESSION + 1}"
    )
    assert {key: body[key] for key in ("result", "code", "message")} == {
        "result": False,
        "code": "VALIDATION_ERROR",
        "message": f"參數驗證失敗: sets: {message}",
    }
    assert len(body["data"]) == 1
    assert {key: body["data"][0][key] for key in ("type", "loc", "msg")} == {
        "type": "too_long",
        "loc": ["body", "sets"],
        "msg": message,
    }


async def _assert_workout_log_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data == {"items": [], "total": 0, "page": 1, "per_page": 20, "total_pages": 0}


async def _create_workout_log(
    client: AsyncClient,
    headers: dict[str, str],
    user_id: int,
) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "title": _TITLE,
            "note": "固定建立備註",
            "start_time": _START_TIME,
            "end_time": _END_TIME,
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    assert data == _workout_log_contract(data["id"], user_id, updated=False)
    return data


async def _assert_workout_log_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    session_id: int,
    user_id: int,
) -> None:
    params = {
        "keyword": "固定早晨",
        "start_date": "2026-06-15",
        "end_date": "2026-06-15",
        "page": 1,
        "per_page": 1,
    }
    data = _success_data(await client.get(_BASE + "/", headers=headers, params=params))
    assert data == {
        "items": [_workout_log_contract(session_id, user_id, updated=False)],
        "total": 1,
        "page": 1,
        "per_page": 1,
        "total_pages": 1,
    }


async def _assert_workout_log_detail(
    client: AsyncClient,
    headers: dict[str, str],
    session_id: int,
    user_id: int,
    *,
    updated: bool,
) -> None:
    response = await client.get(f"{_BASE}/{session_id}", headers=headers)
    assert _success_data(response) == _workout_log_contract(session_id, user_id, updated=updated)


async def _update_workout_log(
    client: AsyncClient,
    headers: dict[str, str],
    session_id: int,
    user_id: int,
) -> None:
    response = await client.patch(
        f"{_BASE}/{session_id}",
        headers=headers,
        json={"title": _UPDATED_TITLE, "note": "固定更新備註"},
    )
    assert _success_data(response) == _workout_log_contract(session_id, user_id, updated=True)


async def _delete_workout_log(client: AsyncClient, headers: dict[str, str], session_id: int) -> None:
    response = await client.delete(f"{_BASE}/{session_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_workout_log_is_missing(client: AsyncClient, headers: dict[str, str], session_id: int) -> None:
    response = await client.get(f"{_BASE}/{session_id}", headers=headers)
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到該訓練紀錄",
        "data": None,
    }


def _workout_log_contract(session_id: int, user_id: int, *, updated: bool) -> dict[str, Any]:
    return {
        "id": session_id,
        "user_id": user_id,
        "title": _UPDATED_TITLE if updated else _TITLE,
        "note": "固定更新備註" if updated else "固定建立備註",
        "start_time": _START_TIME_RESPONSE,
        "end_time": _END_TIME_RESPONSE,
        "sets": [],
        "total_volume": 0.0,
        "duration_minutes": 60,
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]
