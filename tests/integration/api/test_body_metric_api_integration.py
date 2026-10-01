from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from app.utils.date_utils import now_utc, today_tpe
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, BodyMetricFactory

_BASE = "/v1/body-metrics"
_RECORD_DATE = "2026-06-01"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_body_metrics_given_user_without_body_metric_module_will_return_access_denied(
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
        "message": "您沒有 BODY_METRIC 模組的權限",
        "data": None,
    }


async def test_body_metric_lifecycle_given_user_with_body_metric_module_will_create_update_and_delete_log(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_body_metric_list_is_empty(async_client, headers)
    created = await _create_body_metric(async_client, headers)
    log_id = created["id"]
    await _assert_body_metric_is_listed(async_client, headers, log_id, expected_weight=70.5)
    await _assert_latest_body_metric(async_client, headers, log_id, expected_weight=70.5)
    await _update_body_metric(async_client, headers, log_id)
    await _assert_latest_body_metric(async_client, headers, log_id, expected_weight=71.0)
    await _delete_body_metric(async_client, headers, log_id)
    await _assert_latest_body_metric_is_missing(async_client, headers)
    await _assert_body_metric_list_is_empty(async_client, headers)


async def test_create_body_metric_given_duplicate_date_will_return_conflict_and_preserve_original(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    original = await _create_body_metric(async_client, headers)

    duplicate = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"record_date": _RECORD_DATE, "weight": 88},
    )

    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "result": False,
        "code": "RES_CONFLICT",
        "message": "該日期已存在身體數據紀錄，請使用更新功能。",
        "data": None,
    }
    listed = _success_data(await async_client.get(_BASE + "/", headers=headers))
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == original["id"]
    assert listed["items"][0]["weight"] == 70.5


async def test_create_body_metric_given_same_date_after_soft_delete_will_create_new_record(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """H-01 迴歸測試：軟刪除後同一天必須能重新建立，不可永久卡在 uq_body_metric_user_date。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    original = await _create_body_metric(async_client, headers)
    await _delete_body_metric(async_client, headers, original["id"])

    recreated = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"record_date": _RECORD_DATE, "weight": 65.0, "height": 175.0, "body_fat": 15.0},
        )
    )

    assert recreated["id"] != original["id"]
    assert recreated["client_uuid"] != original["client_uuid"]
    _assert_body_metric_contract(recreated, log_id=recreated["id"], expected_weight=65.0)
    await _assert_body_metric_is_listed(async_client, headers, recreated["id"], expected_weight=65.0)


async def test_sync_body_metrics_given_since_cursor_will_return_only_newer_changes_including_deletes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    created = await _create_body_metric(async_client, headers)

    first_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert first_sync["total"] == 1
    synced_item = first_sync["items"][0]
    assert synced_item["id"] == created["id"]
    assert synced_item["client_uuid"] == created["client_uuid"]
    assert synced_item["deleted_at"] is None
    cursor = synced_item["updated_at"]

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    await _delete_body_metric(async_client, headers, created["id"])

    after_delete = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert after_delete["total"] == 1
    deleted_item = after_delete["items"][0]
    assert deleted_item["id"] == created["id"]
    assert deleted_item["deleted_at"] is not None


async def test_sync_body_metrics_given_101_same_timestamp_records_will_return_all_across_two_fixed_since_pages(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    """M-FS-01 契約迴歸：前端 Pull sync 中斷重試會固定用同一個 since 分頁抓完整輪，這裡驗證後端
    `_list_changed_since`（`updated_at > since` + `(updated_at, id)` 排序）本身在 101 筆完全相同
    updated_at 的邊界下，用同一個 since 查兩頁仍能無遺漏、無重複地回傳全部資料——問題出在前端過早
    保存游標，不是後端分頁語意，本測試只鎖住既有後端契約，不改動 app/ 任何檔案。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    other_credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    other_headers = auth_headers(await async_login(async_client, other_credentials))

    same_updated_at = now_utc()
    since_before_batch = same_updated_at - timedelta(microseconds=1)
    created_records: list[tuple[int, str]] = []
    for offset in range(101):
        created_records.append(
            await body_metric_factory.create(
                user_id=credentials.user_id,
                record_date=today_tpe() - timedelta(days=offset),
                updated_at=same_updated_at,
            )
        )
    expected_client_uuids = {client_uuid for _, client_uuid in created_records}
    # 另一個使用者的同一批次時間資料不應混入 owner scope；沿用同一個 updated_at 確保不是靠時間排除。
    await body_metric_factory.create(
        user_id=other_credentials.user_id,
        record_date=today_tpe(),
        updated_at=same_updated_at,
    )

    page1 = _success_data(
        await async_client.get(
            _BASE + "/sync",
            headers=headers,
            params={"since": since_before_batch.isoformat(), "page": 1, "per_page": 100},
        )
    )
    page2 = _success_data(
        await async_client.get(
            _BASE + "/sync",
            headers=headers,
            params={"since": since_before_batch.isoformat(), "page": 2, "per_page": 100},
        )
    )

    assert page1["total"] == 101
    assert page2["total"] == 101
    assert len(page1["items"]) == 100
    assert len(page2["items"]) == 1

    returned_client_uuids = {item["client_uuid"] for item in page1["items"]} | {
        item["client_uuid"] for item in page2["items"]
    }
    assert returned_client_uuids == expected_client_uuids

    other_user_sync = _success_data(
        await async_client.get(
            _BASE + "/sync",
            headers=other_headers,
            params={"since": since_before_batch.isoformat(), "page": 1, "per_page": 100},
        )
    )
    assert other_user_sync["total"] == 1


async def test_create_body_metric_given_missing_height_and_activity_will_return_inherited_authoritative_fields(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-086：離線建立可省略 height／activity_level；後端繼承舊紀錄後，create／sync response 必須回傳繼承後的權威值。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"record_date": "2026-05-01", "weight": 70.0, "height": 172.0, "activity_level": "moderate"},
    )

    created = _success_data(
        await async_client.post(_BASE + "/", headers=headers, json={"record_date": "2026-05-10", "weight": 69.0})
    )
    synced = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    synced_item = next(item for item in synced["items"] if item["id"] == created["id"])

    assert (created["height"], created["activity_level"]) == (172.0, "moderate")
    assert (synced_item["height"], synced_item["activity_level"]) == (172.0, "moderate")


async def test_sync_body_metrics_given_patch_after_cursor_will_return_updated_row_with_full_scalar_dto(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    """R-111：保存 cursor 後 PATCH，舊 since 要回傳更新列與最新代謝快照，sync DTO 與 REST DTO 欄位一致。

    harness 的 outer transaction 內 `now()` 固定，故以 factory 建立較舊的 updated_at 作為 cursor，再由 API PATCH。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    cursor = now_utc() - timedelta(hours=1)
    log_id, _ = await body_metric_factory.create(
        user_id=credentials.user_id, record_date=today_tpe() - timedelta(days=1), updated_at=cursor
    )

    patched = _success_data(await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"weight": 71.0}))
    synced = _success_data(
        await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor.isoformat()})
    )

    assert synced["total"] == 1
    item = synced["items"][0]
    assert item.pop("deleted_at") is None
    assert item == patched
    assert item["weight"] == 71.0
    assert datetime.fromisoformat(item["updated_at"]) > cursor


async def test_sync_body_metrics_given_after_id_keyset_will_page_across_same_timestamp_without_gaps(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body_metric_factory: BodyMetricFactory,
) -> None:
    """R-111：同 updated_at 的多筆資料以 (since, after_id) keyset 翻頁，無遺漏、無重複。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    same_updated_at = now_utc()
    created_ids = {
        (
            await body_metric_factory.create(
                user_id=credentials.user_id,
                record_date=today_tpe() - timedelta(days=offset),
                updated_at=same_updated_at,
            )
        )[0]
        for offset in range(5)
    }

    collected: list[int] = []
    params: dict[str, Any] = {"since": (same_updated_at - timedelta(microseconds=1)).isoformat(), "per_page": 2}
    for _ in range(5):
        page = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params=params))
        if not page["items"]:
            break
        collected.extend(item["id"] for item in page["items"])
        last = page["items"][-1]
        params = {"since": last["updated_at"], "after_id": last["id"], "per_page": 2}

    assert collected == sorted(created_ids)


async def test_body_metric_write_given_numeric_capacity_boundary_will_round_and_reject_overflow(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))

    created = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"record_date": _RECORD_DATE, "weight": "9999.994"},
    )
    data = _success_data(created)
    assert data["weight"] == 9999.99

    overflow = await async_client.patch(
        f"{_BASE}/{data['id']}",
        headers=headers,
        json={"weight": "9999.995"},
    )
    assert overflow.status_code == 422
    assert overflow.json()["code"] == "VALIDATION_ERROR"

    latest = await async_client.get(_BASE + "/latest", headers=headers, params={"as_of_date": _RECORD_DATE})
    assert _success_data(latest)["weight"] == 9999.99


async def test_update_body_metric_given_null_fields_will_reject_weight_and_clear_nullable(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "record_date": _RECORD_DATE,
                "weight": 70.5,
                "height": 175,
                "body_fat": 15,
                "activity_level": "moderate",
            },
        )
    )

    rejected = await async_client.patch(f"{_BASE}/{created['id']}", headers=headers, json={"weight": None})
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "VALIDATION_ERROR"

    cleared = _success_data(
        await async_client.patch(
            f"{_BASE}/{created['id']}",
            headers=headers,
            json={"height": None, "body_fat": None, "activity_level": None},
        )
    )
    assert cleared["weight"] == 70.5
    assert (cleared["height"], cleared["body_fat"], cleared["activity_level"]) == (None, None, None)
    assert (cleared["bmr"], cleared["tdee"], cleared["target_calories"]) == (None, None, None)


async def test_latest_body_metric_given_omitted_date_will_not_read_future_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    headers = auth_headers(await async_login(async_client, credentials))
    today = today_tpe()
    record_dates = (today - timedelta(days=1), today, today + timedelta(days=1))

    for record_date, weight in zip(record_dates, (69, 70, 71), strict=True):
        response = await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"record_date": record_date.isoformat(), "weight": weight},
        )
        assert response.status_code == 200

    omitted = _success_data(await async_client.get(_BASE + "/latest", headers=headers))
    explicit_today = _success_data(
        await async_client.get(_BASE + "/latest", headers=headers, params={"as_of_date": today.isoformat()})
    )
    explicit_future = _success_data(
        await async_client.get(
            _BASE + "/latest",
            headers=headers,
            params={"as_of_date": record_dates[2].isoformat()},
        )
    )

    assert omitted["record_date"] == today.isoformat()
    assert omitted == explicit_today
    assert explicit_future["record_date"] == record_dates[2].isoformat()


async def test_patch_body_metric_given_independent_fields_will_preserve_union_and_recalculate(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.BODY_METRIC}),
        nickname="體態測試",
    )
    headers = auth_headers(await async_login(async_client, credentials))
    profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={"gender": "M", "birthday": "1990-01-01"},
    )
    assert profile.status_code == 200
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "record_date": _RECORD_DATE,
                "weight": 70,
                "height": 175,
                "activity_level": "moderate",
            },
        )
    )

    weight_updated = _success_data(
        await async_client.patch(f"{_BASE}/{created['id']}", headers=headers, json={"weight": 71})
    )
    final = _success_data(await async_client.patch(f"{_BASE}/{created['id']}", headers=headers, json={"height": 180}))

    assert weight_updated["weight"] == 71.0
    assert final["weight"] == 71.0
    assert final["height"] == 180.0
    assert (final["bmr"], final["tdee"], final["target_calories"]).count(None) == 0


async def test_body_metric_given_birthday_boundaries_will_reject_negative_age_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.BODY_METRIC}),
        nickname="生日邊界",
    )
    headers = auth_headers(await async_login(async_client, credentials))
    today = today_tpe()

    future_profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={"gender": "M", "birthday": (today + timedelta(days=1)).isoformat()},
    )
    assert future_profile.status_code == 422
    valid_profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={"gender": "M", "birthday": today.isoformat()},
    )
    assert valid_profile.status_code == 200

    pre_birth = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"record_date": (today - timedelta(days=1)).isoformat(), "weight": 70},
    )
    assert pre_birth.status_code == 400
    assert pre_birth.json()["message"] == "測量日期不可早於生日"

    birthday_log = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "record_date": today.isoformat(),
                "weight": 70,
                "height": 50,
                "activity_level": "sedentary",
            },
        )
    )
    assert birthday_log["record_date"] == today.isoformat()
    assert birthday_log["bmr"] is not None


async def test_patch_body_metric_given_nullable_context_will_distinguish_omit_null_and_value(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.BODY_METRIC}),
        nickname="nullable context",
    )
    headers = auth_headers(await async_login(async_client, credentials))
    profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={"gender": "M", "birthday": "1990-01-01"},
    )
    assert profile.status_code == 200
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "record_date": _RECORD_DATE,
                "weight": 70,
                "height": 175,
                "activity_level": "moderate",
            },
        )
    )
    log_id = created["id"]

    omitted = _success_data(await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"body_fat": 20}))
    _assert_metabolic_context(omitted, height=175.0, activity="moderate", has_snapshot=True)
    no_height = _success_data(await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"height": None}))
    _assert_metabolic_context(no_height, height=None, activity="moderate", has_snapshot=False)
    restored_height = _success_data(
        await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"height": 180})
    )
    _assert_metabolic_context(restored_height, height=180.0, activity="moderate", has_snapshot=True)
    no_activity = _success_data(
        await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"activity_level": None})
    )
    _assert_metabolic_context(no_activity, height=180.0, activity=None, has_snapshot=False)
    restored = _success_data(
        await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"activity_level": "light"})
    )
    _assert_metabolic_context(restored, height=180.0, activity="light", has_snapshot=True)


async def _assert_body_metric_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data == {"items": [], "total": 0, "page": 1, "per_page": 20, "total_pages": 0}


async def _create_body_metric(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "record_date": _RECORD_DATE,
            "weight": 70.5,
            "height": 175.0,
            "body_fat": 15.0,
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    _assert_body_metric_contract(data, log_id=data["id"], expected_weight=70.5)
    return data


async def _assert_body_metric_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    *,
    expected_weight: float,
) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }
    assert len(data["items"]) == 1
    _assert_body_metric_contract(data["items"][0], log_id=log_id, expected_weight=expected_weight)


async def _assert_latest_body_metric(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    *,
    expected_weight: float,
) -> None:
    response = await client.get(_BASE + "/latest", headers=headers, params={"as_of_date": _RECORD_DATE})
    _assert_body_metric_contract(_success_data(response), log_id=log_id, expected_weight=expected_weight)


async def _update_body_metric(client: AsyncClient, headers: dict[str, str], log_id: int) -> None:
    response = await client.patch(f"{_BASE}/{log_id}", headers=headers, json={"weight": 71.0})
    _assert_body_metric_contract(_success_data(response), log_id=log_id, expected_weight=71.0)


async def _delete_body_metric(client: AsyncClient, headers: dict[str, str], log_id: int) -> None:
    response = await client.delete(f"{_BASE}/{log_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_latest_body_metric_is_missing(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get(_BASE + "/latest", headers=headers, params={"as_of_date": _RECORD_DATE})
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到任何身體數據紀錄",
        "data": None,
    }


def _assert_body_metric_contract(data: dict[str, Any], *, log_id: int, expected_weight: float) -> None:
    remaining = dict(data)
    client_uuid = remaining.pop("client_uuid", None)
    updated_at = remaining.pop("updated_at", None)
    assert UUID(client_uuid)
    assert updated_at
    assert remaining == {
        "id": log_id,
        "record_date": _RECORD_DATE,
        "weight": expected_weight,
        "height": 175.0,
        "body_fat": 15.0,
        "activity_level": None,
        "bmr": None,
        "tdee": None,
        "goal_type": "maintain",
        "calorie_offset": 0,
        "target_calories": None,
    }


def _assert_metabolic_context(
    data: dict[str, Any],
    *,
    height: float | None,
    activity: str | None,
    has_snapshot: bool,
) -> None:
    assert data["height"] == height
    assert data["activity_level"] == activity
    values = (data["bmr"], data["tdee"], data["target_calories"])
    assert all(value is not None for value in values) if has_snapshot else values == (None, None, None)


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]
