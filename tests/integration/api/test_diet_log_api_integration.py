from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from app.core.config import settings
from app.features.nutrition.models import DietLog, FoodItem
from app.shared.constants import DIET_LOG_BATCH_MAX_ITEMS, ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/diet-logs"
_FOOD_BASE = "/v1/food-items"
_FOOD_NAME = "交易式原味燕麥"
_FOOD_BRAND = "測試穀物"
_RECORD_DATE = "2026-06-01"
_RECORD_AT = "2026-06-01T04:30:00Z"
_RECORD_INSTANT = datetime(2026, 6, 1, 4, 30, tzinfo=UTC)
_LIST_PARAMS = {"start_date": _RECORD_DATE, "end_date": _RECORD_DATE}
_PUBLIC_FOOD_PAYLOAD: dict[str, object] = {
    "name": _FOOD_NAME,
    "brand": _FOOD_BRAND,
    "description": "建立 DietLog 前的公開來源",
    "serving_amount": 100.0,
    "serving_unit": "g",
    "total_servings": 1.0,
    "calories": 200.0,
    "protein": 10.0,
    "fat": 5.0,
    "carbohydrates": 30.0,
    "sodium": 120.0,
    "sugar": 2.0,
    "fiber": 3.0,
    "saturated_fat": 1.0,
    "trans_fat": 0.0,
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_diet_logs_given_user_without_diet_log_module_will_return_access_denied(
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
        "message": "您沒有 DIET_LOG 模組的權限",
        "data": None,
    }


async def test_diet_log_lifecycle_given_public_food_item_will_persist_fork_snapshot_and_crud_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_diet_log_list_is_empty(async_client, headers)
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log_id, fork_id = await _create_diet_log(async_client, headers, public_food_id)
    await _assert_private_fork_contract(async_client, headers, fork_id, public_food_id, credentials.user_id)
    await _assert_diet_log_is_listed(async_client, headers, log_id, fork_id, 1.5, "lunch", "午餐")
    await _assert_database_state(transactional_session_factory, log_id, fork_id, public_food_id, 1.5, "lunch")

    # 公開來源後續修改不得污染既有 Private Fork 與 Snapshot。
    await _update_public_food(async_client, headers, public_food_id)
    await _update_diet_log(async_client, headers, log_id, fork_id)
    await _assert_private_fork_contract(async_client, headers, fork_id, public_food_id, credentials.user_id)
    await _assert_diet_log_is_listed(async_client, headers, log_id, fork_id, 2.0, "dinner", "晚餐")
    await _assert_database_state(transactional_session_factory, log_id, fork_id, public_food_id, 2.0, "dinner")

    await _delete_diet_log(async_client, headers, log_id)
    await _assert_diet_log_list_is_empty(async_client, headers)
    await _assert_deleted_log_and_retained_fork(transactional_session_factory, log_id, fork_id, public_food_id)


async def test_sync_diet_logs_given_since_cursor_will_return_only_newer_changes_including_deletes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """DietLog 刪除一律軟刪除（delete_log 直接呼叫 soft_delete，無硬刪除分支），可完整驗證 tombstone 路徑。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log_id, _fork_id = await _create_diet_log(async_client, headers, public_food_id)

    first_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert first_sync["total"] == 1
    synced_item = first_sync["items"][0]
    assert synced_item["id"] == log_id
    assert synced_item["deleted_at"] is None
    cursor = synced_item["updated_at"]

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    await _delete_diet_log(async_client, headers, log_id)

    after_delete = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert after_delete["total"] == 1
    deleted_item = after_delete["items"][0]
    assert deleted_item["id"] == log_id
    assert deleted_item["deleted_at"] is not None


async def test_sync_diet_logs_given_patch_after_cursor_will_return_updated_nutrition_and_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-110：保存 cursor 後 PATCH serving_count，sync 要送達新的 logged nutrition 與完整 Snapshot 欄位。

    harness 的 outer transaction 內 `now()` 固定，故 cursor 取較早時間；重點是核對 sync DTO 的內容。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log_id, _ = await _create_diet_log(async_client, headers, public_food_id)
    before_patch = _success_data(await async_client.get(_BASE + "/sync", headers=headers))["items"][0]
    old_cursor = (datetime.fromisoformat(before_patch["updated_at"]) - timedelta(hours=1)).isoformat()

    patched = _success_data(await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"serving_count": 3}))
    synced = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": old_cursor}))

    assert synced["total"] == 1
    item = synced["items"][0]
    assert item.pop("deleted_at") is None
    assert item == patched
    assert item["serving_count"] == 3
    for snapshot_field in ("snapshot_food_name", "snapshot_brand", "snapshot_unit", "food_item_id"):
        assert item[snapshot_field] == before_patch[snapshot_field]
    assert item["logged_calories"] == before_patch["logged_calories"] * 2


async def test_sync_diet_logs_given_same_timestamp_logs_will_page_with_after_id_without_gaps(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-110：同一 request transaction 建立的多筆 log 共用 updated_at，after_id keyset 跨頁無遺漏、無重複。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    created_ids = [(await _create_diet_log(async_client, headers, public_food_id))[0] for _ in range(3)]

    collected: list[int] = []
    first = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"per_page": 2}))
    assert len({item["updated_at"] for item in first["items"]}) == 1
    since_before = (datetime.fromisoformat(first["items"][0]["updated_at"]) - timedelta(microseconds=1)).isoformat()
    params: dict[str, Any] = {"since": since_before, "per_page": 2}
    for _ in range(4):
        page = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params=params))
        if not page["items"]:
            break
        collected.extend(item["id"] for item in page["items"])
        last = page["items"][-1]
        params = {"since": last["updated_at"], "after_id": last["id"], "per_page": 2}

    assert collected == sorted(created_ids)


async def test_sync_diet_logs_given_referenced_fork_deleted_will_return_log_with_null_food_item_id(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-071：刪除被引用的 Private Fork 後，DietLog 的 food_item_id 清空並推進 updated_at，Snapshot 不變。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log_id, fork_id = await _create_diet_log(async_client, headers, public_food_id)
    before = next(
        item
        for item in _success_data(await async_client.get(_BASE + "/sync", headers=headers))["items"]
        if item["id"] == log_id
    )
    assert before["food_item_id"] == fork_id

    deleted = await async_client.delete(f"{_FOOD_BASE}/{fork_id}", headers=headers)
    assert deleted.status_code == 200
    after = _success_data(
        await async_client.get(_BASE + "/sync", headers=headers, params={"since": before["updated_at"]})
    )

    item = next(row for row in after["items"] if row["id"] == log_id)
    assert item["food_item_id"] is None
    assert item["snapshot_food_name"] == before["snapshot_food_name"]
    assert item["logged_calories"] == before["logged_calories"]
    assert datetime.fromisoformat(item["updated_at"]) > datetime.fromisoformat(before["updated_at"])


async def test_sync_food_items_given_public_root_with_fork_deleted_will_return_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """公開食物一旦被 Fork 過，刪除就會走軟刪除（見 delete_food），FoodItem sync 端點應能回報 tombstone。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    await _create_diet_log(async_client, headers, public_food_id)

    cursor_sync = _success_data(await async_client.get(_FOOD_BASE + "/sync", headers=headers))
    root_item = next(item for item in cursor_sync["items"] if item["id"] == public_food_id)
    cursor = root_item["updated_at"]

    response = await async_client.delete(f"{_FOOD_BASE}/{public_food_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"] is True

    after_delete = _success_data(
        await async_client.get(_FOOD_BASE + "/sync", headers=headers, params={"since": cursor})
    )
    deleted_item = next(item for item in after_delete["items"] if item["id"] == public_food_id)
    assert deleted_item["deleted_at"] is not None


async def test_create_diet_log_given_resent_client_uuid_will_return_same_resource_without_double_fork(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """離線同步冪等性：重送同一個 client_uuid 應回傳既有紀錄，且不重跑 Fork（同一個 forked food_item_id）。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    payload = {
        "food_item_id": public_food_id,
        "serving_count": 1.5,
        "meal_type": "lunch",
        "record_at": _RECORD_AT,
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000003",
    }

    first = await async_client.post(_BASE + "/", headers=headers, json=payload)
    second = await async_client.post(_BASE + "/", headers=headers, json=payload)

    first_data = _success_data(first)
    second_data = _success_data(second)
    assert first_data["id"] == second_data["id"]
    assert first_data["food_item_id"] == second_data["food_item_id"]


async def test_create_diet_log_given_client_uuid_resent_after_delete_will_return_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-B20-01：已刪除飲食紀錄的建立請求被重送時回傳該 tombstone，不回 500、也不重新建立。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    payload = {
        "food_item_id": public_food_id,
        "serving_count": 1.0,
        "meal_type": "lunch",
        "record_at": _RECORD_AT,
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000013",
    }
    created = _success_data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    assert (await async_client.delete(f"{_BASE}/{created['id']}", headers=headers)).status_code == 200

    resent = await async_client.post(_BASE + "/", headers=headers, json=payload)

    assert _success_data(resent)["id"] == created["id"]


async def test_private_nutrition_resources_given_admin_uses_regular_routes_will_preserve_owner_boundary(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, owner_headers, credentials.user_id)
    log_id, fork_id = await _create_diet_log(async_client, owner_headers, public_food_id)
    admin_headers = await _admin_headers(async_client)

    food_read = await async_client.get(f"{_FOOD_BASE}/{fork_id}", headers=admin_headers)
    food_update = await async_client.patch(
        f"{_FOOD_BASE}/{fork_id}", headers=admin_headers, json={"name": "管理員改寫"}
    )
    food_delete = await async_client.delete(f"{_FOOD_BASE}/{fork_id}", headers=admin_headers)
    log_update = await async_client.patch(f"{_BASE}/{log_id}", headers=admin_headers, json={"serving_count": 2.0})
    log_delete = await async_client.delete(f"{_BASE}/{log_id}", headers=admin_headers)

    statuses = [food_read, food_update, food_delete, log_update, log_delete]
    assert [response.status_code for response in statuses] == [403, 403, 403, 403, 403]
    await _assert_private_fork_contract(async_client, owner_headers, fork_id, public_food_id, credentials.user_id)
    await _assert_diet_log_is_listed(async_client, owner_headers, log_id, fork_id, 1.5, "lunch", "午餐")


async def test_diet_log_given_referenced_fork_hard_deleted_will_keep_snapshot_and_scale_by_ratio(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-056：Private Fork 硬刪除後外鍵 SET NULL，DietLog 保留 Snapshot；改份數時依既有 Snapshot 等比縮放。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"food_item_id": public_food_id, "serving_count": 1.5, "meal_type": "lunch", "record_at": _RECORD_AT},
        )
    )
    fork_id = log["food_item_id"]

    assert (await async_client.delete(f"{_FOOD_BASE}/{fork_id}", headers=headers)).status_code == 200
    listed = _success_data(await async_client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS))["items"]
    [orphaned] = [item for item in listed if item["id"] == log["id"]]
    scaled = _success_data(await async_client.patch(f"{_BASE}/{log['id']}", headers=headers, json={"serving_count": 3}))

    assert orphaned["food_item_id"] is None
    assert (orphaned["snapshot_food_name"], orphaned["snapshot_brand"]) == (_FOOD_NAME, _FOOD_BRAND)
    assert scaled["food_item_id"] is None
    for field in ("logged_calories", "logged_protein", "logged_fat", "logged_carbs"):
        assert Decimal(str(scaled[field])) == Decimal(str(log[field])) * 2, field


async def test_create_diet_logs_batch_given_items_over_limit_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG}))
    token = await async_login(async_client, credentials)
    items = [
        {
            "food_item_id": 1,
            "serving_count": 1.0,
            "meal_type": "lunch",
            "record_at": _RECORD_AT,
        }
        for _ in range(DIET_LOG_BATCH_MAX_ITEMS + 1)
    ]

    response = await async_client.post(
        _BASE + "/batch",
        headers=auth_headers(token),
        json={"items": items},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["result"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"].startswith("參數驗證失敗: items:")
    assert body["data"][0]["loc"] == ["body", "items"]
    assert body["data"][0]["type"] == "too_long"
    assert body["data"][0]["ctx"]["max_length"] == DIET_LOG_BATCH_MAX_ITEMS


async def test_create_diet_logs_batch_given_nutrient_product_overflow_will_rollback_entire_batch(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """公開食物由另一位使用者建立，確保送出批次的使用者這時還沒有自己的 fork——
    這樣才能真正驗證「批次中途 rollback 時，本應在批次內建立的 fork 也一併撤銷」，
    而不是誤用一筆早已存在的 fork（建立即分支後，同一位使用者自建食物當下就會拿到 fork）。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    food_payload = {**_PUBLIC_FOOD_PAYLOAD, "calories": "999999999.9"}
    public_food_id = _success_data(
        await async_client.post(_FOOD_BASE + "/", headers=creator_headers, json=food_payload)
    )["parent_id"]
    item = {"food_item_id": public_food_id, "meal_type": "lunch", "record_at": _RECORD_AT}

    response = await async_client.post(
        _BASE + "/batch",
        headers=headers,
        json={"items": [{**item, "serving_count": 1}, {**item, "serving_count": 2}]},
    )

    assert response.status_code == 400
    assert response.json() == {
        "result": False,
        "code": "BIZ_RULE_VIOLATION",
        "message": "攝取份數使營養素總量超出可儲存範圍，請調整份數",
        "data": None,
    }
    await _assert_numeric_overflow_batch_rolled_back(transactional_session_factory, credentials.user_id, public_food_id)


async def test_diet_log_summary_given_logs_on_two_days_will_group_by_tpe_date_desc(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """GROUP BY 分頁不可附加主鍵排序（原本每次 500）；依台北曆日新到舊分組加總。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_id = await _create_public_food(async_client, headers, credentials.user_id)
    for serving, record_at in (
        (1, "2026-06-01T12:00:00+08:00"),
        (2, "2026-06-01T19:00:00+08:00"),
        (1, "2026-06-02T08:00:00+08:00"),
    ):
        payload = {"food_item_id": public_id, "serving_count": serving, "meal_type": "lunch", "record_at": record_at}
        assert (await async_client.post(_BASE + "/", headers=headers, json=payload)).status_code == 200

    response = await async_client.get(
        _BASE + "/summary", headers=headers, params={"start_date": "2026-06-01", "end_date": "2026-06-02"}
    )

    rows = _success_data(response)["items"]
    assert [(row["target_date"], row["record_count"], float(row["total_calories"])) for row in rows] == [
        ("2026-06-02", 1, 200.0),
        ("2026-06-01", 2, 600.0),
    ]


async def test_diet_log_given_second_user_will_isolate_rows_writes_and_batch_references(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-059：一般 User 不能改刪他人 DietLog；search／summary／analytics／sync 不含他人 active 或 tombstone；
    batch 先放合法項再引用他人 Private FoodItem 時整批拒絕，先前項目的 DietLog 與 Fork 都不持久化。"""
    modules = frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB})
    owner = await api_user_factory.create(module_codes=modules)
    intruder = await api_user_factory.create(module_codes=modules)
    owner_headers = auth_headers(await async_login(async_client, owner))
    intruder_headers = auth_headers(await async_login(async_client, intruder))
    creator_headers = auth_headers(
        await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB})))
    )
    public_id = _success_data(
        await async_client.post(_FOOD_BASE + "/", headers=creator_headers, json=_PUBLIC_FOOD_PAYLOAD)
    )["parent_id"]
    kept_id, _fork_id = await _create_diet_log(async_client, owner_headers, public_id)
    tombstone_id, _ = await _create_diet_log(async_client, owner_headers, public_id)
    assert (await async_client.delete(f"{_BASE}/{tombstone_id}", headers=owner_headers)).status_code == 200

    patched = await async_client.patch(f"{_BASE}/{kept_id}", headers=intruder_headers, json={"serving_count": 9})
    deleted = await async_client.delete(f"{_BASE}/{kept_id}", headers=intruder_headers)
    assert (patched.status_code, deleted.status_code) == (403, 403)
    for path in ("/", "/summary", "/analytics", "/sync"):
        params = {} if path == "/sync" else _LIST_PARAMS
        data = _success_data(await async_client.get(_BASE + path, headers=intruder_headers, params=params))
        assert data.get("items", data.get("daily")) == [], path

    intruder_food_id = _success_data(
        await async_client.post(
            _FOOD_BASE + "/", headers=intruder_headers, json={**_PUBLIC_FOOD_PAYLOAD, "name": "他人私有"}
        )
    )["id"]
    unforked_public_id = _success_data(
        await async_client.post(
            _FOOD_BASE + "/", headers=creator_headers, json={**_PUBLIC_FOOD_PAYLOAD, "name": "未分支"}
        )
    )["parent_id"]
    item = {"meal_type": "lunch", "record_at": _RECORD_AT, "serving_count": 1}
    batch = await async_client.post(
        _BASE + "/batch",
        headers=owner_headers,
        json={"items": [{**item, "food_item_id": unforked_public_id}, {**item, "food_item_id": intruder_food_id}]},
    )

    assert batch.status_code == 403
    await _assert_numeric_overflow_batch_rolled_back(
        transactional_session_factory, owner.user_id, unforked_public_id, 2
    )
    await _assert_diet_log_is_listed(async_client, owner_headers, kept_id, _fork_id, 1.5, "lunch", "午餐")


async def test_create_diet_logs_batch_given_multiple_items_will_keep_input_order_and_persist(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-061：成功 batch 的回應順序與欄位對應輸入，且讀回可見。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    first_food = _success_data(await async_client.post(_FOOD_BASE + "/", headers=headers, json=_PUBLIC_FOOD_PAYLOAD))
    second_food = _success_data(
        await async_client.post(_FOOD_BASE + "/", headers=headers, json={**_PUBLIC_FOOD_PAYLOAD, "name": "第二種食物"})
    )
    items = [
        {
            "food_item_id": first_food["parent_id"],
            "serving_count": 1,
            "meal_type": "breakfast",
            "record_at": _RECORD_AT,
        },
        {"food_item_id": second_food["parent_id"], "serving_count": 2, "meal_type": "dinner", "record_at": _RECORD_AT},
    ]

    response = await async_client.post(_BASE + "/batch", headers=headers, json={"items": items})

    assert response.status_code == 200
    created = response.json()["data"]
    assert [(log["food_item_id"], log["meal_type"], float(log["serving_count"])) for log in created] == [
        (first_food["id"], "breakfast", 1.0),
        (second_food["id"], "dinner", 2.0),
    ]
    assert [log["snapshot_food_name"] for log in created] == [_FOOD_NAME, "第二種食物"]
    listed = _success_data(await async_client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS))["items"]
    assert {log["id"] for log in listed} == {log["id"] for log in created}


async def test_update_diet_log_given_null_fields_will_reject_required_and_omit_serving_count(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    public_food_id = await _create_public_food(async_client, headers, credentials.user_id)
    log_id, fork_id = await _create_diet_log(async_client, headers, public_food_id)

    for field_name in ("meal_type", "record_at"):
        response = await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={field_name: None})
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"

    unchanged = _success_data(
        await async_client.patch(f"{_BASE}/{log_id}", headers=headers, json={"serving_count": None})
    )
    assert unchanged["serving_count"] == 1.5
    assert unchanged["meal_type"] == "lunch"
    await _assert_database_state(transactional_session_factory, log_id, fork_id, public_food_id, 1.5, "lunch")


async def test_patch_body_metric_given_profile_plan_changed_will_preserve_historical_plan_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    body_metric_base = "/v1/body-metrics"

    credentials = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.BODY_METRIC}),
        nickname="歷史計畫快照",
    )
    headers = auth_headers(await async_login(async_client, credentials))

    original_profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={
            "gender": "M",
            "birthday": "1990-01-01",
            "goal_type": "cut",
            "calorie_offset": -500,
        },
    )
    assert original_profile.status_code == 200

    created = _success_data(
        await async_client.post(
            body_metric_base + "/",
            headers=headers,
            json={
                "record_date": _RECORD_DATE,
                "weight": 70,
                "height": 175,
                "activity_level": "moderate",
            },
        )
    )

    assert created["goal_type"] == "cut"
    assert created["calorie_offset"] == -500
    assert created["target_calories"] is not None

    changed_profile = await async_client.patch(
        "/v1/users/me",
        headers=headers,
        json={
            "goal_type": "bulk",
            "calorie_offset": 300,
        },
    )
    assert changed_profile.status_code == 200

    updated = _success_data(
        await async_client.patch(
            f"{body_metric_base}/{created['id']}",
            headers=headers,
            json={"weight": 71},
        )
    )

    assert updated["weight"] == 71.0
    assert updated["goal_type"] == "cut"
    assert updated["calorie_offset"] == -500

    expected_target = round(
        max(
            updated["tdee"] + updated["calorie_offset"],
            updated["bmr"],
        )
    )
    assert updated["target_calories"] == expected_target

    persisted = _success_data(
        await async_client.get(
            body_metric_base + "/latest",
            headers=headers,
            params={"as_of_date": _RECORD_DATE},
        )
    )

    assert persisted["goal_type"] == "cut"
    assert persisted["calorie_offset"] == -500
    assert persisted["target_calories"] == expected_target


async def _assert_diet_log_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    assert _success_data(response) == {
        "items": [],
        "total": 0,
        "page": 1,
        "per_page": 20,
        "total_pages": 0,
    }


def _strip_sync_meta(data: dict[str, Any]) -> dict[str, Any]:
    """驗證並移除 FoodItem 回應動態的 client_uuid／updated_at，回傳可與 _food_contract 比較的剩餘欄位。"""
    remaining = dict(data)
    client_uuid = remaining.pop("client_uuid", None)
    updated_at = remaining.pop("updated_at", None)
    assert UUID(client_uuid)
    assert updated_at
    return remaining


async def _create_public_food(client: AsyncClient, headers: dict[str, str], creator_id: int) -> int:
    """建立即分支：回傳公開根項目的 id（data["parent_id"]），不是回應本身的 id（那是建立者自己的私人 fork）。"""
    response = await client.post(_FOOD_BASE + "/", headers=headers, json=_PUBLIC_FOOD_PAYLOAD)
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    assert isinstance(data["parent_id"], int) and data["parent_id"] > 0
    assert _strip_sync_meta(data) == _food_contract(
        data["id"], creator_id, is_public=False, parent_id=data["parent_id"]
    )
    return data["parent_id"]


async def _create_diet_log(
    client: AsyncClient,
    headers: dict[str, str],
    public_food_id: int,
) -> tuple[int, int]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "food_item_id": public_food_id,
            "serving_count": 1.5,
            "meal_type": "lunch",
            "record_at": _RECORD_AT,
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    assert isinstance(data["food_item_id"], int) and data["food_item_id"] != public_food_id
    assert _strip_sync_meta(data) == _diet_log_contract(data["id"], data["food_item_id"], 1.5, "lunch", "午餐")
    return data["id"], data["food_item_id"]


async def _assert_private_fork_contract(
    client: AsyncClient,
    headers: dict[str, str],
    fork_id: int,
    public_food_id: int,
    creator_id: int,
) -> None:
    detail = _success_data(await client.get(f"{_FOOD_BASE}/{fork_id}", headers=headers))
    assert _strip_sync_meta(detail) == _food_contract(fork_id, creator_id, is_public=False, parent_id=public_food_id)

    response = await client.get(
        _FOOD_BASE + "/",
        headers=headers,
        params={"scope": "mine", "keyword": _FOOD_NAME, "sort_by": "created_at", "order": "asc"},
    )
    assert _success_data(response) == {
        "items": [detail],
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }


async def _update_public_food(client: AsyncClient, headers: dict[str, str], public_food_id: int) -> None:
    response = await client.patch(
        f"{_FOOD_BASE}/{public_food_id}",
        headers=headers,
        json={
            "name": "已修改的公開燕麥",
            "brand": "新版品牌",
            "serving_unit": "ml",
            "calories": 999.0,
            "protein": 99.0,
            "fat": 88.0,
            "carbohydrates": 77.0,
            "sodium": 999.0,
        },
    )
    data = _success_data(response)
    assert data["id"] == public_food_id
    assert data["name"] == "已修改的公開燕麥"
    assert data["calories"] == 999.0


async def _update_diet_log(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    fork_id: int,
) -> None:
    response = await client.patch(
        f"{_BASE}/{log_id}",
        headers=headers,
        json={"serving_count": 2.0, "meal_type": "dinner"},
    )
    assert _strip_sync_meta(_success_data(response)) == _diet_log_contract(log_id, fork_id, 2.0, "dinner", "晚餐")


async def _assert_diet_log_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    log_id: int,
    fork_id: int,
    serving_count: float,
    meal_type: str,
    meal_type_label: str,
) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    data = _success_data(response)
    data["items"] = [_strip_sync_meta(item) for item in data["items"]]
    assert data == {
        "items": [_diet_log_contract(log_id, fork_id, serving_count, meal_type, meal_type_label)],
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }


async def _delete_diet_log(client: AsyncClient, headers: dict[str, str], log_id: int) -> None:
    response = await client.delete(f"{_BASE}/{log_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_database_state(
    session_factory: AsyncSessionFactory,
    log_id: int,
    fork_id: int,
    public_food_id: int,
    serving_count: float,
    meal_type: str,
) -> None:
    async with session_factory() as session:
        fork = await session.get(FoodItem, fork_id)
        log = await session.get(DietLog, log_id)

    assert fork is not None
    assert (fork.creator_id, fork.parent_id, fork.is_public, fork.name, fork.brand, fork.serving_unit) == (
        log.user_id if log else None,
        public_food_id,
        False,
        _FOOD_NAME,
        _FOOD_BRAND,
        "g",
    )
    assert log is not None
    count = Decimal(str(serving_count)).quantize(Decimal("0.00"))
    assert (log.food_item_id, log.meal_type, log.record_at, log.serving_count) == (
        fork_id,
        meal_type,
        _RECORD_INSTANT,
        count,
    )
    assert (log.snapshot_food_name, log.snapshot_brand, log.snapshot_unit) == (_FOOD_NAME, _FOOD_BRAND, "g")
    assert (log.logged_calories, log.logged_protein, log.logged_fat, log.logged_carbs, log.logged_sodium) == (
        Decimal("200.0") * count,
        Decimal("10.00") * count,
        Decimal("5.00") * count,
        Decimal("30.00") * count,
        Decimal("120") * count,
    )


async def _assert_deleted_log_and_retained_fork(
    session_factory: AsyncSessionFactory,
    log_id: int,
    fork_id: int,
    public_food_id: int,
) -> None:
    async with session_factory() as session:
        deleted_log = await session.get(DietLog, log_id)
        retained_fork = await session.get(FoodItem, fork_id)

    assert deleted_log is not None
    assert deleted_log.deleted_at is not None
    assert retained_fork is not None
    assert (retained_fork.parent_id, retained_fork.is_public, retained_fork.name) == (
        public_food_id,
        False,
        _FOOD_NAME,
    )


async def _assert_numeric_overflow_batch_rolled_back(
    session_factory: AsyncSessionFactory,
    user_id: int,
    public_food_id: int,
    expected_log_count: int = 0,
) -> None:
    async with session_factory() as session:
        log_count = await session.scalar(select(func.count()).select_from(DietLog).where(DietLog.user_id == user_id))
        # 只數「送出批次的這個使用者」自己名下的 fork——公開根項目底下可能還有建立者自己那筆
        # 建立即分支自動產生、且已經正常提交的 fork，不屬於這次要驗證 rollback 的範圍。
        fork_count = await session.scalar(
            select(func.count())
            .select_from(FoodItem)
            .where(FoodItem.parent_id == public_food_id, FoodItem.creator_id == user_id)
        )

    assert log_count == expected_log_count
    assert fork_count == 0


def _food_contract(
    food_id: int,
    creator_id: int,
    *,
    is_public: bool,
    parent_id: int | None,
) -> dict[str, Any]:
    return {
        "id": food_id,
        **_PUBLIC_FOOD_PAYLOAD,
        "vendors": [],
        "category_id": None,
        "category_name": None,
        "manufacturer": None,
        "caffeine": None,
        "allergens": None,
        "is_public": is_public,
        "creator_id": creator_id,
        "parent_id": parent_id,
        "image_url": None,
        "display_title": f"{_FOOD_BRAND} {_FOOD_NAME}",
        "source_label": _FOOD_BRAND,
    }


def _diet_log_contract(
    log_id: int,
    fork_id: int,
    serving_count: float,
    meal_type: str,
    meal_type_label: str,
) -> dict[str, Any]:
    return {
        "id": log_id,
        "food_item_id": fork_id,
        "record_at": _RECORD_AT,
        "meal_type": meal_type,
        "serving_count": serving_count,
        "snapshot_food_name": _FOOD_NAME,
        "snapshot_brand": _FOOD_BRAND,
        "snapshot_unit": "g",
        "logged_calories": 200.0 * serving_count,
        "logged_protein": 10.0 * serving_count,
        "logged_fat": 5.0 * serving_count,
        "logged_carbs": 30.0 * serving_count,
        "logged_sodium": 120.0 * serving_count,
        "meal_type_label": meal_type_label,
        "display_title": f"{_FOOD_BRAND} {_FOOD_NAME} (x{serving_count:.2f})",
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    data = body.get("data")
    assert isinstance(data, dict)
    assert body == {"result": True, "code": "SUCCESS", "message": "Success", "data": data}
    return data


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)
