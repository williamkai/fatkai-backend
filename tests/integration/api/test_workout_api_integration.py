from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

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


async def test_create_workout_given_client_uuid_owned_by_other_user_will_return_conflict_without_leak(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-034：client_uuid 全表唯一；撞到他人的場次時回 409，不回傳他人資料也不新增任何場次。"""
    modules = frozenset({ModuleCode.WORKOUT_LOG})
    owner_headers = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))
    other_headers = auth_headers(await async_login(async_client, await api_user_factory.create(module_codes=modules)))
    payload = {"title": "UUID 衝突測試", "start_time": _START_TIME, "sets": [], "client_uuid": str(UUID(int=4242))}
    owned = _success_data(await async_client.post(_BASE + "/", headers=owner_headers, json=payload))

    collided = await async_client.post(_BASE + "/", headers=other_headers, json={**payload, "title": "他人"})

    assert collided.status_code == 409
    assert collided.json() == {
        "result": False,
        "code": "RES_CONFLICT",
        "message": "用戶端識別碼衝突，請重新產生後再試一次。",
        "data": None,
    }
    await _assert_workout_log_list_is_empty(async_client, other_headers)
    owner_items = _success_data(await async_client.get(_BASE + "/", headers=owner_headers))["items"]
    assert [item["id"] for item in owner_items] == [owned["id"]]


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


async def test_sync_workout_logs_given_since_cursor_will_return_only_newer_changes_including_deletes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    created = await _create_workout_log(async_client, headers, credentials.user_id)

    first_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert first_sync["total"] == 1
    synced_item = first_sync["items"][0]
    assert synced_item["id"] == created["id"]
    assert synced_item["client_uuid"] == created["client_uuid"]
    assert synced_item["deleted_at"] is None
    cursor = synced_item["updated_at"]

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    await _delete_workout_log(async_client, headers, created["id"])

    after_delete = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert after_delete["total"] == 1
    deleted_item = after_delete["items"][0]
    assert deleted_item["id"] == created["id"]
    assert deleted_item["deleted_at"] is not None


async def test_sync_workout_logs_given_sets_only_update_will_still_bump_cursor(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """update_session 只改 sets、沒有任何 session 純量欄位變動時，updated_at 仍要前進（見本次修正）。"""
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)

    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"title": "只改 sets", "start_time": _START_TIME, "sets": []},
        )
    )
    session_id = created["id"]

    cursor_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    cursor = next(item for item in cursor_sync["items"] if item["id"] == session_id)["updated_at"]

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    response = await async_client.patch(
        f"{_BASE}/{session_id}",
        headers=headers,
        json={"sets": [{"exercise_id": exercise_id, "weight": 10.0, "reps": 5}]},
    )
    assert response.status_code == 200

    after_sets_update = _success_data(
        await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor})
    )
    assert after_sets_update["total"] == 1
    updated_item = after_sets_update["items"][0]
    assert updated_item["id"] == session_id
    assert len(updated_item["sets"]) == 1


async def test_sync_workout_logs_given_sets_update_will_return_nested_sets_in_order_then_tombstone_on_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-108：sets-only PATCH 後核對 nested Set 欄位與順序；含 Sets 的 Session 刪除後以 root tombstone 通知。"""
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)
    created = _success_data(
        await async_client.post(
            _BASE + "/", headers=headers, json={"title": "多組", "start_time": _START_TIME, "sets": []}
        )
    )
    session_id = created["id"]
    sets_payload = [
        {"exercise_id": exercise_id, "weight": 10.0, "reps": 5},
        {"exercise_id": exercise_id, "weight": 20.0, "reps": 3},
        {"exercise_id": exercise_id, "weight": 15.0, "reps": 4},
    ]
    patched = await async_client.patch(f"{_BASE}/{session_id}", headers=headers, json={"sets": sets_payload})
    assert patched.status_code == 200

    synced_item = next(
        item
        for item in _success_data(await async_client.get(_BASE + "/sync", headers=headers))["items"]
        if item["id"] == session_id
    )

    assert [(row["exercise_id"], row["weight"], row["reps"]) for row in synced_item["sets"]] == [
        (exercise_id, 10.0, 5),
        (exercise_id, 20.0, 3),
        (exercise_id, 15.0, 4),
    ]
    assert synced_item["deleted_at"] is None

    await _delete_workout_log(async_client, headers, session_id)
    tombstone = next(
        item
        for item in _success_data(await async_client.get(_BASE + "/sync", headers=headers))["items"]
        if item["id"] == session_id
    )
    assert tombstone["deleted_at"] is not None


async def test_sync_workout_logs_given_same_timestamp_sessions_will_page_with_after_id_without_gaps(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-108：同一 transaction 時間建立的多筆 Session，以 (since, after_id) keyset 跨頁無遺漏、無重複。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.WORKOUT_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))
    created_ids = [(await _create_workout_log(async_client, headers, credentials.user_id))["id"] for _ in range(3)]

    first = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"per_page": 2}))
    assert len({item["updated_at"] for item in first["items"]}) == 1
    since_before = (datetime.fromisoformat(first["items"][0]["updated_at"]) - timedelta(microseconds=1)).isoformat()
    collected: list[int] = []
    params: dict[str, Any] = {"since": since_before, "per_page": 2}
    for _ in range(4):
        page = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params=params))
        if not page["items"]:
            break
        collected.extend(item["id"] for item in page["items"])
        last = page["items"][-1]
        params = {"since": last["updated_at"], "after_id": last["id"], "per_page": 2}

    assert collected == sorted(created_ids)


async def test_create_workout_log_given_resent_client_uuid_will_return_same_resource_without_double_fork(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """離線同步冪等性：重送同一個 client_uuid 應回傳既有場次，且不重跑 sets 的 Fork+建立迴圈。"""
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)
    payload = {
        "title": "冪等測試訓練",
        "start_time": _START_TIME,
        "sets": [{"exercise_id": exercise_id, "weight": 20.0, "reps": 10}],
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000004",
    }

    first = _success_data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    second = _success_data(await async_client.post(_BASE + "/", headers=headers, json=payload))

    assert first["id"] == second["id"]
    assert len(first["sets"]) == 1
    assert len(second["sets"]) == 1
    assert first["sets"][0]["id"] == second["sets"][0]["id"]
    assert first["sets"][0]["exercise_id"] == second["sets"][0]["exercise_id"]


async def test_create_workout_log_given_client_uuid_resent_after_delete_will_return_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-B20-01：已刪除訓練場次的建立請求被重送時回傳該 tombstone（含當時的組數），不回 500。"""
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG})
    )
    headers = auth_headers(await async_login(async_client, credentials))
    exercise_id = await _create_numeric_test_exercise(async_client, headers)
    payload = {
        "title": "刪除後重送",
        "start_time": _START_TIME,
        "sets": [{"exercise_id": exercise_id, "weight": 20.0, "reps": 10}],
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000014",
    }
    created = _success_data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    assert (await async_client.delete(f"{_BASE}/{created['id']}", headers=headers)).status_code == 200

    resent = _success_data(await async_client.post(_BASE + "/", headers=headers, json=payload))

    assert resent["id"] == created["id"]
    assert len(resent["sets"]) == 1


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


async def test_workout_log_set_given_exercise_without_image_will_expose_null_exercise_image_url(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """驗證 exercise_image_url 契約：新 loader（joinedload image_file）不影響無圖片動作的建立與查詢。"""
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
                "title": "圖片欄位驗證",
                "start_time": _START_TIME,
                "sets": [{"exercise_id": exercise_id, "weight": 10.0, "reps": 5}],
            },
        )
    )
    assert created["sets"][0]["exercise_image_url"] is None

    detail = _success_data(await async_client.get(f"{_BASE}/{created['id']}", headers=headers))
    assert detail["sets"][0]["exercise_image_url"] is None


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
    assert _strip_sync_meta(data) == _workout_log_contract(data["id"], user_id, updated=False)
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
    data["items"] = [_strip_sync_meta(item) for item in data["items"]]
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
    assert _strip_sync_meta(_success_data(response)) == _workout_log_contract(session_id, user_id, updated=updated)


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
    assert _strip_sync_meta(_success_data(response)) == _workout_log_contract(session_id, user_id, updated=True)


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


def _strip_sync_meta(data: dict[str, Any]) -> dict[str, Any]:
    """驗證並移除動態的 client_uuid／updated_at，回傳可與 _workout_log_contract 比較的剩餘欄位。"""
    remaining = dict(data)
    client_uuid = remaining.pop("client_uuid", None)
    updated_at = remaining.pop("updated_at", None)
    assert UUID(client_uuid)
    assert updated_at
    return remaining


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
