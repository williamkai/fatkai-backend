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


async def test_workout_write_openapi_given_shared_rate_budget_will_document_429(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "429" in paths[_BASE + "/"]["post"]["responses"]
    assert "429" in paths[_BASE + "/{session_id}"]["patch"]["responses"]
    schemas = response.json()["components"]["schemas"]
    assert "set_order" not in schemas["WorkoutSetCreate"]["properties"]
    assert "set_order" in schemas["WorkoutSetRead"]["properties"]


async def test_workout_dashboard_given_oversized_filter_will_return_422_before_query(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(
        _BASE + "/dashboard",
        headers=headers,
        json={
            "start_date": "2026-07-01",
            "end_date": "2026-07-31",
            "exercise_ids": list(range(1, 102)),
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_workout_numeric_boundary_given_decimal_weight_will_persist_filter_and_reject_overflow(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)

    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "title": "Decimal邊界訓練",
                "start_time": _START_TIME,
                "sets": [{"exercise_id": exercise_id, "weight": "22.55", "reps": 8, "rpe": "8.55"}],
            },
        )
    )
    assert created["sets"][0]["weight"] == 22.55
    assert created["sets"][0]["rpe"] == 8.6
    private_exercise_id = created["sets"][0]["exercise_id"]

    metadata = _success_data(
        await async_client.get(
            _BASE + "/filters/metadata",
            headers=headers,
            params={"start_date": "2026-06-15", "end_date": "2026-06-15"},
        )
    )
    assert metadata["exercises"] == [
        {
            "id": private_exercise_id,
            "name": "Decimal測試動作",
            "part": "胸",
            "exercise_type": "槓鈴",
        }
    ]

    included = await _get_numeric_dashboard(async_client, headers, private_exercise_id, "22.55")
    excluded = await _get_numeric_dashboard(async_client, headers, private_exercise_id, "22.56")
    assert included["parts_progress"][0]["exercises"][0]["daily_records"][0]["sets"][0]["weight"] == 22.55
    daily_record = included["parts_progress"][0]["exercises"][0]["daily_records"][0]
    assert daily_record["max_weight"] == 22.55
    assert daily_record["avg_weight"] == 22.55
    assert daily_record["total_volume"] == 180.4
    assert excluded["parts_progress"] == []

    overflow = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={
            "title": "超界訓練",
            "start_time": _START_TIME,
            "sets": [{"exercise_id": exercise_id, "weight": "999999.995", "reps": 1}],
        },
    )
    assert overflow.status_code == 422
    assert overflow.json()["code"] == "VALIDATION_ERROR"


async def test_update_workout_given_null_fields_will_reject_start_time_and_clear_nullable(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))
    workout = await _create_workout_log(async_client, headers, credentials.user_id)

    rejected = await async_client.patch(
        f"{_BASE}/{workout['id']}",
        headers=headers,
        json={"start_time": None},
    )
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "VALIDATION_ERROR"

    cleared = _success_data(
        await async_client.patch(
            f"{_BASE}/{workout['id']}",
            headers=headers,
            json={"title": None, "note": None, "end_time": None, "sets": None},
        )
    )
    assert cleared["start_time"] == _START_TIME_RESPONSE
    assert (cleared["title"], cleared["note"], cleared["end_time"]) == (None, None, None)
    assert cleared["sets"] == [] and cleared["duration_minutes"] is None


async def test_workout_time_range_given_before_equal_and_single_field_patch_will_preserve_invariant(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))

    invalid_create = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"start_time": "2026-06-15T02:00:00Z", "end_time": "2026-06-15T01:59:59Z"},
    )
    assert invalid_create.status_code == 422

    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"start_time": "2026-06-15T02:00:00Z", "end_time": "2026-06-15T02:00:00Z"},
        )
    )
    session_id = created["id"]
    assert created["duration_minutes"] == 0

    invalid_end = await async_client.patch(
        f"{_BASE}/{session_id}", headers=headers, json={"end_time": "2026-06-15T01:59:59Z"}
    )
    assert invalid_end.status_code == 400

    valid_end = _success_data(
        await async_client.patch(f"{_BASE}/{session_id}", headers=headers, json={"end_time": "2026-06-15T03:00:00Z"})
    )
    assert valid_end["duration_minutes"] == 60

    invalid_start = await async_client.patch(
        f"{_BASE}/{session_id}", headers=headers, json={"start_time": "2026-06-15T03:00:01Z"}
    )
    assert invalid_start.status_code == 400
    persisted = _success_data(await async_client.get(f"{_BASE}/{session_id}", headers=headers))
    assert persisted["start_time"] == "2026-06-15T02:00:00Z"
    assert persisted["end_time"] == "2026-06-15T03:00:00Z"


async def test_search_workout_logs_given_equal_start_time_will_paginate_by_descending_id(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))
    created_ids = []
    for title in ("同時訓練一", "同時訓練二", "同時訓練三"):
        response = await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"title": title, "start_time": _START_TIME},
        )
        created_ids.append(_success_data(response)["id"])

    page_ids = []
    for page in (1, 2, 3):
        response = await async_client.get(_BASE + "/", headers=headers, params={"page": page, "per_page": 1})
        page_ids.append(_success_data(response)["items"][0]["id"])

    assert page_ids == sorted(created_ids, reverse=True)
    assert len(set(page_ids)) == 3


async def test_workout_dashboard_given_same_day_multiple_sessions_will_flatten_with_stable_order(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset(
            {
                ModuleCode.EXERCISE_LIB,
                ModuleCode.WORKOUT_LOG,
            }
        )
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)

    morning = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "title": "上午胸部",
                "start_time": "2026-06-15T01:00:00Z",
                "sets": [
                    {
                        "exercise_id": exercise_id,
                        "weight": "70",
                        "reps": 10,
                    },
                    {
                        "exercise_id": exercise_id,
                        "weight": "72",
                        "reps": 8,
                    },
                ],
            },
        )
    )

    evening = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "title": "晚上胸部",
                "start_time": "2026-06-15T10:00:00Z",
                "sets": [
                    {
                        "exercise_id": exercise_id,
                        "weight": "80",
                        "reps": 8,
                    },
                    {
                        "exercise_id": exercise_id,
                        "weight": "82",
                        "reps": 6,
                    },
                ],
            },
        )
    )

    private_exercise_id = morning["sets"][0]["exercise_id"]
    assert evening["sets"][0]["exercise_id"] == private_exercise_id

    payload = {
        "start_date": "2026-06-15",
        "end_date": "2026-06-15",
        "exercise_ids": [private_exercise_id],
    }

    first = _success_data(
        await async_client.post(
            _BASE + "/dashboard",
            headers=headers,
            json=payload,
        )
    )
    second = _success_data(
        await async_client.post(
            _BASE + "/dashboard",
            headers=headers,
            json=payload,
        )
    )

    assert second == first

    record = first["parts_progress"][0]["exercises"][0]["daily_records"][0]
    assert record["record_date"] == "2026-06-15"
    assert record["total_sets"] == 4

    assert [
        (
            item["session_id"],
            item["session_start_time"],
            item["set_order"],
            item["set_id"],
        )
        for item in record["sets"]
    ] == [
        (
            morning["id"],
            "2026-06-15T01:00:00Z",
            1,
            morning["sets"][0]["id"],
        ),
        (
            morning["id"],
            "2026-06-15T01:00:00Z",
            2,
            morning["sets"][1]["id"],
        ),
        (
            evening["id"],
            "2026-06-15T10:00:00Z",
            1,
            evening["sets"][0]["id"],
        ),
        (
            evening["id"],
            "2026-06-15T10:00:00Z",
            2,
            evening["sets"][1]["id"],
        ),
    ]


async def _assert_workout_log_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data == {"items": [], "total": 0, "page": 1, "per_page": 20, "total_pages": 0}


async def _create_numeric_test_exercise(client: AsyncClient, headers: dict[str, str]) -> int:
    response = await client.post(
        "/v1/exercises/",
        headers=headers,
        json={"name": "Decimal測試動作", "part": "胸", "exercise_type": "槓鈴"},
    )
    exercise_id = _success_data(response)["id"]
    assert isinstance(exercise_id, int)
    return exercise_id


async def _get_numeric_dashboard(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    threshold: str,
) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/dashboard",
        headers=headers,
        json={
            "start_date": "2026-06-15",
            "end_date": "2026-06-15",
            "min_weight_thresholds": {str(exercise_id): threshold},
        },
    )
    return _success_data(response)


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
