from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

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
"""scope=mine：建立即分支後，"我建立的" 這個測試身分實際持有的是自己的私人 fork（is_public=False，
且已被自己 Fork 過，不會落在 mine 額外納入的「尚未 Fork 的公開」那段）——lifecycle 測試追蹤的正是這個 fork。"""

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
    parent_id = created["parent_id"]
    await _assert_food_item_is_listed(async_client, headers, food_id, credentials.user_id, parent_id)
    await _assert_food_item_detail(
        async_client, headers, food_id, credentials.user_id, 165.0, _INITIAL_DESCRIPTION, parent_id
    )
    await _update_food_item(async_client, headers, food_id, credentials.user_id, parent_id)
    await _assert_food_item_detail(
        async_client, headers, food_id, credentials.user_id, 160.0, _UPDATED_DESCRIPTION, parent_id
    )
    await _delete_food_item(async_client, headers, food_id)
    await _assert_food_item_is_missing(async_client, headers, food_id)
    # 刪除自己的 fork 不影響共筆公開根項目本身；這裡沒有其他人 fork 過它，一併刪除根項目才能讓清單真正歸零。
    await _delete_food_item(async_client, headers, parent_id)
    await _assert_food_item_list_is_empty(async_client, headers)


async def test_sync_food_items_given_since_cursor_will_return_only_newer_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """
    刪除一律軟刪除並保留 tombstone，刪除路徑見 test_sync_food_items_given_*_deleted_*。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    # 建立即分支：一次 create 會同時產生公開根項目與自己的私人 fork，兩者都屬於「自己的 sync 範圍」。
    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)

    first_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert first_sync["total"] == 2
    items_by_id = {item["id"]: item for item in first_sync["items"]}
    assert set(items_by_id) == {created["id"], created["parent_id"]}
    fork_item = items_by_id[created["id"]]
    assert fork_item["client_uuid"] == created["client_uuid"]
    assert fork_item["deleted_at"] is None
    root_item = items_by_id[created["parent_id"]]
    assert root_item["deleted_at"] is None
    cursor = max(fork_item["updated_at"], root_item["updated_at"])

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}


async def test_sync_food_items_given_patch_after_cursor_will_return_updated_fork(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """保存 cursor 後 PATCH 自己的 Fork，舊 since 增量同步要回傳更新後的內容。

    harness 的 outer transaction 內 `now()` 固定，故 cursor 取較早時間；重點是核對 sync DTO 內容。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)
    first = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    old_cursor = (datetime.fromisoformat(first["items"][0]["updated_at"]) - timedelta(hours=1)).isoformat()

    patched = await async_client.patch(
        f"{_BASE}/{created['id']}", headers=headers, json={"description": _UPDATED_DESCRIPTION}
    )
    assert patched.status_code == 200
    synced = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": old_cursor}))

    fork_item = next(item for item in synced["items"] if item["id"] == created["id"])
    assert fork_item["description"] == _UPDATED_DESCRIPTION
    assert fork_item["deleted_at"] is None


async def test_sync_food_items_given_unused_public_root_deleted_will_return_tombstone_to_other_user(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """沒有被 Fork 的 Public root 刪除後也是軟刪除，其他 User 的增量同步要收到 tombstone。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    other_headers = auth_headers(await async_login(async_client, other))
    created = await _create_food_item(async_client, creator_headers, creator_id=creator.user_id)
    root_id, fork_id = created["parent_id"], created["id"]
    mirrored = _success_data(await async_client.get(_BASE + "/sync", headers=other_headers))
    root_item = next(item for item in mirrored["items"] if item["id"] == root_id)

    await _delete_food_item(async_client, creator_headers, fork_id)
    await _delete_food_item(async_client, creator_headers, root_id)

    after = _success_data(
        await async_client.get(_BASE + "/sync", headers=other_headers, params={"since": root_item["updated_at"]})
    )
    tombstone = next(item for item in after["items"] if item["id"] == root_id)
    assert tombstone["deleted_at"] is not None


async def test_delete_food_item_given_own_fork_deleted_will_allow_forking_same_public_root_again(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Fork 改為軟刪除後，uq_food_fork 必須排除已刪除列，同一位 User 才能再次 Fork 同一個公版食物。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    headers = auth_headers(await async_login(async_client, user))
    root_id = (await _create_food_item(async_client, creator_headers, creator_id=creator.user_id))["parent_id"]

    def log_payload() -> dict[str, object]:
        return {
            "food_item_id": root_id,
            "serving_count": 1,
            "meal_type": "lunch",
            "record_at": "2026-06-01T04:00:00Z",
        }

    first_fork = _success_data(await async_client.post("/v1/diet-logs/", headers=headers, json=log_payload()))[
        "food_item_id"
    ]
    await _delete_food_item(async_client, headers, first_fork)

    second = await async_client.post("/v1/diet-logs/", headers=headers, json=log_payload())

    second_fork = _success_data(second)["food_item_id"]
    assert second_fork not in (None, first_fork)


async def test_food_pagination_given_shared_updated_at_will_return_disjoint_complete_pages(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """同一交易內建立的資料 updated_at 相同，search 翻頁與 sync keyset 翻頁都依 id 決勝，不重複也不遺漏。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    expected: set[int] = set()
    for index in range(3):
        root_id, fork_id = await _create_scope_food(async_client, headers, f"分頁契約食物{index}")
        expected |= {root_id, fork_id}

    search_pages = []
    for page in (1, 2, 3):
        params = {"scope": "all", "keyword": "分頁契約食物", "page": page, "per_page": 2}
        search_pages.append(
            [
                item["id"]
                for item in _success_data(await async_client.get(_BASE + "/", headers=headers, params=params))["items"]
            ]
        )

    synced: list[int] = []
    params: dict[str, str | int] = {"per_page": 2}
    while True:
        items = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params=params))["items"]
        synced.extend(item["id"] for item in items)
        if len(items) < 2:
            break
        params = {"per_page": 2, "since": items[-1]["updated_at"], "after_id": items[-1]["id"]}

    assert [len(page) for page in search_pages] == [2, 2, 2]
    assert sorted(sum(search_pages, [])) == sorted(expected)
    assert sorted(synced) == sorted(expected)


async def test_sync_food_items_given_other_users_public_item_will_be_visible(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """FoodItem 是全站共用的 wiki 目錄：sync 回傳範圍是「所有 Public」加上「自己的 Private」，不是只查自己的。"""
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    created = await _create_food_item(async_client, owner_headers, creator_id=owner.user_id)

    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    other_headers = auth_headers(await async_login(async_client, other))

    other_sync = _success_data(await async_client.get(_BASE + "/sync", headers=other_headers))
    other_ids = {item["id"] for item in other_sync["items"]}
    # 公開根項目（parent_id）對其他人可見；owner 自己的私人 fork（id）不可見。
    assert created["parent_id"] in other_ids
    assert created["id"] not in other_ids


async def test_create_food_item_given_resent_client_uuid_will_return_same_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """離線同步冪等性：重送同一個 client_uuid 應回傳既有資源，而不是報名稱重複衝突或建立第二筆。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    payload = {
        "name": "冪等測試食物",
        "brand": "測試品牌",
        "description": None,
        "serving_amount": 100.0,
        "serving_unit": "g",
        "total_servings": 1.0,
        "calories": 100.0,
        "protein": 5.0,
        "fat": 2.0,
        "carbohydrates": 10.0,
        "sodium": None,
        "sugar": None,
        "fiber": None,
        "saturated_fat": None,
        "trans_fat": None,
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000001",
    }

    first = await async_client.post(_BASE + "/", headers=headers, json=payload)
    second = await async_client.post(_BASE + "/", headers=headers, json=payload)

    first_data = _success_data(first)
    second_data = _success_data(second)
    assert first_data["id"] == second_data["id"]


async def test_create_food_item_given_reused_fork_and_resent_new_uuid_will_not_overwrite_later_edit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-001：已有 Fork 時以新 client_uuid 撞名建立，Fork 要換成新鍵；之後重送同一個新鍵不得再覆寫期間的編輯。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    key_a, key_b = "b6f1c8e2-6b1a-4c1a-9f1a-0000000000c1", "b6f1c8e2-6b1a-4c1a-9f1a-0000000000d2"
    base = {
        "name": "換鍵測試食物",
        "brand": "測試品牌",
        "serving_amount": 100.0,
        "serving_unit": "g",
        "total_servings": 1.0,
        "protein": 5.0,
        "fat": 2.0,
        "carbohydrates": 10.0,
    }

    first = _success_data(
        await async_client.post(_BASE + "/", headers=headers, json={**base, "calories": 100.0, "client_uuid": key_a})
    )
    reused_payload = {**base, "calories": 120.0, "client_uuid": key_b}
    reused = _success_data(await async_client.post(_BASE + "/", headers=headers, json=reused_payload))
    assert reused["id"] == first["id"]
    assert reused["client_uuid"] == key_b
    assert reused["calories"] == 120.0

    edited = await async_client.patch(f"{_BASE}/{first['id']}", headers=headers, json={"calories": 150.0})
    assert edited.status_code == 200
    replay = _success_data(await async_client.post(_BASE + "/", headers=headers, json=reused_payload))

    assert replay["id"] == first["id"]
    assert replay["calories"] == 150.0


async def test_create_food_item_given_calories_beyond_numeric_capacity_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={
            "name": "超出Numeric範圍的食物",
            "calories": "1000000000",
            "protein": 0,
            "fat": 0,
            "carbohydrates": 0,
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_update_food_item_given_null_fields_will_reject_required_and_clear_nullable(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)
    food_id = created["id"]
    required_fields = [
        "name",
        "serving_amount",
        "serving_unit",
        "total_servings",
        "calories",
        "protein",
        "fat",
        "carbohydrates",
    ]

    for field_name in required_fields:
        response = await async_client.patch(f"{_BASE}/{food_id}", headers=headers, json={field_name: None})
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"

    cleared = _success_data(
        await async_client.patch(
            f"{_BASE}/{food_id}",
            headers=headers,
            json={"brand": None, "description": None, "sodium": None},
        )
    )
    assert cleared["name"] == _FOOD_NAME
    assert cleared["calories"] == 165.0
    assert (cleared["brand"], cleared["description"], cleared["sodium"]) == (None, None, None)


async def test_update_food_item_given_duplicate_root_key_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    first_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    second_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    first_headers = auth_headers(await async_login(async_client, first_user))
    second_headers = auth_headers(await async_login(async_client, second_user))
    # 名稱重複衝突檢查只套用在「公開根項目」上（見 update_food 的 food_item.is_public 判斷），
    # _create_collision_food 回傳的是各自的私人 fork，這裡要用 parent_id 找回各自的公開根項目。
    first = await _create_collision_food(async_client, first_headers, name="Food Global PATCH甲")
    second = await _create_collision_food(async_client, second_headers, name="Food Global PATCH乙")

    response = await async_client.patch(
        f"{_BASE}/{second['parent_id']}",
        headers=second_headers,
        json={"name": "food global patch甲", "brand": "food patch碰撞品牌"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    rows = [
        _success_data(await async_client.get(f"{_BASE}/{first['parent_id']}", headers=first_headers)),
        _success_data(await async_client.get(f"{_BASE}/{second['parent_id']}", headers=second_headers)),
    ]
    assert [row["name"] for row in rows] == ["Food Global PATCH甲", "Food Global PATCH乙"]


async def test_create_food_item_given_other_creator_same_public_identity_will_fork_shared_root(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """建立即分支：不同使用者手打同名同品牌的食物時，第二個使用者會 fork 第一個人建立的公開根項目，
    而不是回 409——回傳的是第二個使用者自己的私人 fork。"""
    first_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    second_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    first_headers = auth_headers(await async_login(async_client, first_user))
    second_headers = auth_headers(await async_login(async_client, second_user))
    first = await _create_collision_food(async_client, first_headers, name="Global Public Food")

    response = await async_client.post(
        _BASE + "/",
        headers=second_headers,
        json=_collision_food_payload("global public food", brand="food patch碰撞品牌"),
    )

    second = _success_data(response)
    assert second["id"] != first["id"]
    assert second["parent_id"] == first["parent_id"]
    assert (second["is_public"], second["creator_id"]) == (False, second_user.user_id)


async def test_update_food_given_already_hard_deleted_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """unused Public root 被 hard DELETE 後 PATCH 應鎖定 active-only 查詢直接回 404，不可 500。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)
    food_id = created["id"]

    await _delete_food_item(async_client, headers, food_id)

    response = await async_client.patch(f"{_BASE}/{food_id}", headers=headers, json={"description": "不應寫入"})

    assert response.status_code == 404


async def test_delete_public_food_given_existing_fork_will_tombstone_source_and_preserve_lineage(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    consumer = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    consumer_headers = auth_headers(await async_login(async_client, consumer))
    # _create_collision_food 回傳的是 creator 自己的私人 fork；source_root_id（parent_id）才是
    # 真正要被 consumer diet-log 引用、之後要被刪除測試 tombstone 行為的公開根項目。
    source = await _create_collision_food(async_client, creator_headers, name="Tombstone Public Food")
    source_root_id = source["parent_id"]
    log = _success_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=consumer_headers,
            json={"food_item_id": source_root_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )

    await _delete_food_item(async_client, creator_headers, source_root_id)

    await _assert_food_item_is_missing(async_client, creator_headers, source_root_id)
    fork = _success_data(await async_client.get(f"{_BASE}/{log['food_item_id']}", headers=consumer_headers))
    assert (fork["is_public"], fork["parent_id"]) == (False, source_root_id)
    replacement = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=consumer_headers,
            json=_collision_food_payload("tombstone public food", brand="food patch碰撞品牌"),
        )
    )
    assert replacement["parent_id"] != source_root_id


async def test_food_search_scope_given_public_and_private_fork_will_match_canonical_sets(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    # 建立即分支：owner 建立自己的食物時也會立刻自動 fork 一份給自己，
    # 所以 owner 名下這時已經有一筆私人項目（own_fork_id），不是等到後面 diet-log 別人的食物才有。
    own_root_id, own_fork_id = await _create_scope_food(async_client, owner_headers, "Scope契約食物自建")
    source_root_id, _source_fork_id = await _create_scope_food(async_client, other_headers, "Scope契約食物來源")
    log = _success_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=owner_headers,
            json={
                "food_item_id": source_root_id,
                "serving_count": 1,
                "meal_type": "lunch",
                "record_at": "2026-07-19T12:00:00+08:00",
            },
        )
    )
    fork_id = log["food_item_id"]

    all_ids = await _search_food_scope(async_client, owner_headers, "all")
    mine_ids = await _search_food_scope(async_client, owner_headers, "mine")
    smart_ids = await _search_food_scope(async_client, owner_headers, "smart")
    omitted_ids = await _search_food_scope(async_client, owner_headers, None)

    # all：所有公開項目 ∪ owner 自己的私人項目（own_fork_id／fork_id），不做 Fork 排除。
    assert all_ids == omitted_ids == {own_root_id, source_root_id, own_fork_id, fork_id}
    assert mine_ids == {own_fork_id, fork_id}
    # own_root_id 已經被 owner 自己 fork 過（own_fork_id），所以不再出現在 smart 的 valid_public 那一半。
    assert smart_ids == {own_fork_id, fork_id}


async def test_food_search_scope_given_own_unforked_public_root_will_include_it_in_mine_and_smart(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """mine 包含自己建立且尚未被自己 Fork 的 Public root；all 為 Public ∪ 自己的 Private。"""
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    own_root_id, own_fork_id = await _create_scope_food(async_client, owner_headers, "Scope契約食物未分支")
    other_root_id, other_fork_id = await _create_scope_food(async_client, other_headers, "Scope契約食物他人")
    deleted = await async_client.delete(f"{_BASE}/{own_fork_id}", headers=owner_headers)
    assert deleted.status_code == 200

    all_ids = await _search_food_scope(async_client, owner_headers, "all")
    mine_ids = await _search_food_scope(async_client, owner_headers, "mine")
    smart_ids = await _search_food_scope(async_client, owner_headers, "smart")

    assert all_ids == {own_root_id, other_root_id}
    assert mine_ids == {own_root_id}
    assert smart_ids == {own_root_id, other_root_id}
    assert other_fork_id not in all_ids | mine_ids | smart_ids


async def test_food_update_given_public_and_private_will_apply_wiki_and_owner_permissions(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    collaborator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    collaborator_headers = auth_headers(await async_login(async_client, collaborator))
    public_id, _creator_fork_id = await _create_scope_food(async_client, creator_headers, "Wiki契約食物")
    log = _success_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=collaborator_headers,
            json={
                "food_item_id": public_id,
                "serving_count": 1,
                "meal_type": "lunch",
                "record_at": "2026-07-19T12:00:00+08:00",
            },
        )
    )
    fork_id = log["food_item_id"]

    public_update = _success_data(
        await async_client.patch(
            f"{_BASE}/{public_id}", headers=collaborator_headers, json={"description": "Wiki協作更新"}
        )
    )
    private_denied = await async_client.patch(
        f"{_BASE}/{fork_id}", headers=creator_headers, json={"description": "不應寫入"}
    )
    private_update = _success_data(
        await async_client.patch(f"{_BASE}/{fork_id}", headers=collaborator_headers, json={"description": "私人更新"})
    )

    assert public_update["creator_id"] == creator.user_id and public_update["description"] == "Wiki協作更新"
    assert private_denied.status_code == 404
    assert private_update["creator_id"] == collaborator.user_id and private_update["description"] == "私人更新"


async def test_food_update_openapi_given_schema_will_document_wiki_and_automatic_fork_contract(
    async_client: AsyncClient,
) -> None:
    description = (await async_client.get("/openapi.json")).json()["paths"][f"{_BASE}/{{food_id}}"]["patch"][
        "description"
    ]

    assert "Wiki 協作模式" in description
    assert "Private FoodItem / Fork" in description
    assert "建立引用 Public FoodItem 的 DietLog 時自動產生" in description
    assert "應先執行 Fork 操作" not in description


async def test_food_delete_openapi_given_schema_will_document_tombstone_contract_not_permanent_delete(
    async_client: AsyncClient,
) -> None:
    """generated OpenAPI 不可再承諾一律永久刪除，須明定公版有 Fork 時改為 tombstone。"""
    description = (await async_client.get("/openapi.json")).json()["paths"][f"{_BASE}/{{food_id}}"]["delete"][
        "description"
    ]

    assert "永久刪除食物資料" not in description
    assert "Soft Delete" in description
    assert "parent_id" in description


async def test_search_food_items_given_wildcard_keyword_will_match_literal_text_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """C：keyword 內的 % 與 _ 是字面文字，不是 LIKE 萬用字元。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    _, literal_fork_id = await _create_scope_food(async_client, headers, "百分比%_契約食物")
    await _create_scope_food(async_client, headers, "無關契約食物")

    found: dict[str, set[int]] = {}
    for keyword in ("%", "_", "比%_"):
        params = {"scope": "mine", "keyword": keyword}
        data = _success_data(await async_client.get(_BASE + "/", headers=headers, params=params))
        found[keyword] = {item["id"] for item in data["items"]}

    assert found == {"%": {literal_fork_id}, "_": {literal_fork_id}, "比%_": {literal_fork_id}}


async def _create_scope_food(client: AsyncClient, headers: dict[str, str], name: str) -> tuple[int, int]:
    """建立即分支：回傳 (公開根項目 id, 建立者自己的私人 fork id)。"""
    data = _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "calories": 1, "protein": 1, "fat": 1, "carbohydrates": 1},
        )
    )
    fork_id, root_id = data["id"], data["parent_id"]
    assert isinstance(fork_id, int) and isinstance(root_id, int)
    return root_id, fork_id


async def _search_food_scope(client: AsyncClient, headers: dict[str, str], scope: str | None) -> set[int]:
    params = {"keyword": "Scope契約食物", "sort_by": "created_at", "order": "asc"}
    if scope is not None:
        params["scope"] = scope
    data = _success_data(await client.get(_BASE + "/", headers=headers, params=params))
    return {item["id"] for item in data["items"]}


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
    # 建立即分支：回傳的是使用者自己的私人 fork，不是公開根項目本身；parent_id 指向那個根項目。
    assert isinstance(data["parent_id"], int) and data["parent_id"] > 0
    assert _strip_sync_meta(data) == _food_item_contract(
        data["id"], creator_id, 165.0, _INITIAL_DESCRIPTION, is_public=False, parent_id=data["parent_id"]
    )
    return data


async def _create_collision_food(client: AsyncClient, headers: dict[str, str], *, name: str) -> dict[str, Any]:
    response = await client.post(_BASE + "/", headers=headers, json=_collision_food_payload(name))
    return _success_data(response)


def _collision_food_payload(name: str, *, brand: str = "Food PATCH碰撞品牌") -> dict[str, object]:
    return {"name": name, "brand": brand, "calories": 1, "protein": 1, "fat": 1, "carbohydrates": 1}


async def _assert_food_item_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    creator_id: int,
    parent_id: int,
) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    data = _success_data(response)
    data["items"] = [_strip_sync_meta(item) for item in data["items"]]
    assert data == {
        "items": [
            _food_item_contract(food_id, creator_id, 165.0, _INITIAL_DESCRIPTION, is_public=False, parent_id=parent_id)
        ],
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
    parent_id: int,
) -> None:
    response = await client.get(f"{_BASE}/{food_id}", headers=headers)
    assert _strip_sync_meta(_success_data(response)) == _food_item_contract(
        food_id, creator_id, calories, description, is_public=False, parent_id=parent_id
    )


async def _update_food_item(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    creator_id: int,
    parent_id: int,
) -> None:
    response = await client.patch(
        f"{_BASE}/{food_id}",
        headers=headers,
        json={"calories": 160.0, "description": _UPDATED_DESCRIPTION},
    )
    assert _strip_sync_meta(_success_data(response)) == _food_item_contract(
        food_id, creator_id, 160.0, _UPDATED_DESCRIPTION, is_public=False, parent_id=parent_id
    )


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


def _strip_sync_meta(data: dict[str, Any]) -> dict[str, Any]:
    """驗證並移除動態的 client_uuid／updated_at，回傳可與 _food_item_contract 比較的剩餘欄位。"""
    remaining = dict(data)
    client_uuid = remaining.pop("client_uuid", None)
    updated_at = remaining.pop("updated_at", None)
    assert UUID(client_uuid)
    assert updated_at
    return remaining


def _food_item_contract(
    food_id: int,
    creator_id: int,
    calories: float,
    description: str,
    *,
    is_public: bool,
    parent_id: int | None,
) -> dict[str, Any]:
    return {
        "id": food_id,
        "name": _FOOD_NAME,
        "brand": "新鮮",
        "vendors": [],
        "category_id": None,
        "category_name": None,
        "manufacturer": None,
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
        "caffeine": None,
        "allergens": None,
        "is_public": is_public,
        "creator_id": creator_id,
        "parent_id": parent_id,
        "image_url": None,
        "display_title": "新鮮 交易式雞胸肉",
        "source_label": "新鮮",
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    data = body.get("data")
    assert isinstance(data, dict)
    assert body == {"result": True, "code": "SUCCESS", "message": "Success", "data": data}
    return data
