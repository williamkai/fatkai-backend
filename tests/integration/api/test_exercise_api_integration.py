from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/exercises"
_EXERCISE_NAME = "交易式槓鈴臥推"
_LIST_PARAMS = {"scope": "mine", "keyword": _EXERCISE_NAME, "sort_by": "name", "order": "asc"}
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
    parent_id = created["parent_id"]
    await _assert_exercise_is_listed(async_client, headers, exercise_id, credentials.user_id, parent_id)
    await _assert_exercise_detail(async_client, headers, exercise_id, credentials.user_id, "基礎胸部訓練", parent_id)
    await _update_exercise(async_client, headers, exercise_id, credentials.user_id, parent_id)
    await _assert_exercise_detail(
        async_client, headers, exercise_id, credentials.user_id, "更新後的動作說明", parent_id
    )
    await _delete_exercise(async_client, headers, exercise_id)
    await _assert_exercise_is_missing(async_client, headers, exercise_id)
    # 刪除自己的 fork 不影響共筆公開根項目本身；這裡沒有其他人 fork 過它，一併刪除根項目才能讓清單真正歸零。
    await _delete_exercise(async_client, headers, parent_id)
    await _assert_exercise_list_is_empty(async_client, headers)


async def test_sync_exercises_given_since_cursor_will_return_only_newer_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """
    刪除一律軟刪除並保留 tombstone，刪除路徑見 test_sync_exercises_given_*_deleted_*。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    # 建立即分支：一次 create 會同時產生公開根項目與自己的私人 fork，兩者都屬於「自己的 sync 範圍」。
    created = await _create_exercise(async_client, headers, creator_id=credentials.user_id)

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


async def test_sync_exercises_given_other_users_public_item_will_be_visible(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Exercise 是全站共用的 wiki 目錄：sync 回傳範圍是「所有 Public」加上「自己的 Private」，不是只查自己的。"""
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    created = await _create_exercise(async_client, owner_headers, creator_id=owner.user_id)

    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    other_headers = auth_headers(await async_login(async_client, other))

    other_sync = _success_data(await async_client.get(_BASE + "/sync", headers=other_headers))
    other_ids = {item["id"] for item in other_sync["items"]}
    # 公開根項目（parent_id）對其他人可見；owner 自己的私人 fork（id）不可見。
    assert created["parent_id"] in other_ids
    assert created["id"] not in other_ids


async def test_sync_exercises_given_referenced_public_root_deleted_will_return_tombstone_to_other_user(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """被他人 Workout 引用的 Public root 會軟刪除，其他 User 以舊 cursor 同步要收到 tombstone。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    consumer = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    consumer_headers = auth_headers(await async_login(async_client, consumer))
    source = await _create_collision_exercise(async_client, creator_headers, name="Sync Tombstone Exercise")
    root_id = source["parent_id"]
    _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=consumer_headers,
            json={"start_time": "2026-07-19T12:00:00+08:00", "sets": [{"exercise_id": root_id, "reps": 8}]},
        )
    )
    mirrored = _success_data(await async_client.get(_BASE + "/sync", headers=consumer_headers))
    root_item = next(item for item in mirrored["items"] if item["id"] == root_id)
    assert root_item["deleted_at"] is None

    await _delete_exercise(async_client, creator_headers, root_id)

    after_delete = _success_data(
        await async_client.get(_BASE + "/sync", headers=consumer_headers, params={"since": root_item["updated_at"]})
    )
    tombstone = next(item for item in after_delete["items"] if item["id"] == root_id)
    assert tombstone["deleted_at"] is not None


async def test_sync_exercises_given_unused_public_root_deleted_will_return_tombstone_to_other_user(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """沒有任何引用的 Public root 刪除後也是軟刪除，其他 User 的增量同步要收到 tombstone。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    other_headers = auth_headers(await async_login(async_client, other))
    created = await _create_exercise(async_client, creator_headers, creator_id=creator.user_id)
    root_id, fork_id = created["parent_id"], created["id"]
    mirrored = _success_data(await async_client.get(_BASE + "/sync", headers=other_headers))
    root_item = next(item for item in mirrored["items"] if item["id"] == root_id)

    await _delete_exercise(async_client, creator_headers, fork_id)
    await _delete_exercise(async_client, creator_headers, root_id)

    after = _success_data(
        await async_client.get(_BASE + "/sync", headers=other_headers, params={"since": root_item["updated_at"]})
    )
    tombstone = next(item for item in after["items"] if item["id"] == root_id)
    assert tombstone["deleted_at"] is not None


async def test_sync_exercises_given_same_timestamp_rows_will_page_with_after_id_without_gaps(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """同一 request 建立的 Public root／owner Fork 共用 updated_at，after_id keyset 跨頁無遺漏、無重複。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    created_ids: set[int] = set()
    for index in range(2):
        created = await _create_collision_exercise(async_client, headers, name=f"Sync Keyset Exercise {index}")
        created_ids |= {created["id"], created["parent_id"]}

    first = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"per_page": 3}))
    since_before = (datetime.fromisoformat(first["items"][0]["updated_at"]) - timedelta(microseconds=1)).isoformat()
    collected: list[int] = []
    params: dict[str, Any] = {"since": since_before, "per_page": 3}
    for _ in range(4):
        page = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params=params))
        if not page["items"]:
            break
        collected.extend(item["id"] for item in page["items"])
        last = page["items"][-1]
        params = {"since": last["updated_at"], "after_id": last["id"], "per_page": 3}

    assert len(collected) == len(set(collected))
    assert created_ids <= set(collected)


async def test_sync_exercises_given_patch_after_cursor_will_return_updated_row(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """保存 cursor 後 PATCH 自己的 Fork，舊 since 增量同步要回傳更新後的內容。

    harness 的 outer transaction 內 `now()` 固定，故 cursor 取較早時間；重點是核對 sync DTO 內容。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    created = await _create_exercise(async_client, headers, creator_id=credentials.user_id)
    first = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    old_cursor = (datetime.fromisoformat(first["items"][0]["updated_at"]) - timedelta(hours=1)).isoformat()

    await _update_exercise(async_client, headers, created["id"], credentials.user_id, created["parent_id"])
    synced = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": old_cursor}))

    fork_item = next(item for item in synced["items"] if item["id"] == created["id"])
    assert fork_item["description"] == "更新後的動作說明"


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


async def test_create_exercise_given_resent_client_uuid_will_return_same_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """離線同步冪等性：重送同一個 client_uuid 應回傳既有資源，而不是報名稱重複衝突或建立第二筆。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    payload = {
        "name": "冪等測試動作",
        "part": "測試部位",
        "exercise_type": None,
        "description": None,
        "client_uuid": "b6f1c8e2-6b1a-4c1a-9f1a-000000000002",
    }

    first = await async_client.post(_BASE + "/", headers=headers, json=payload)
    second = await async_client.post(_BASE + "/", headers=headers, json=payload)

    first_data = _success_data(first)
    second_data = _success_data(second)
    assert first_data["id"] == second_data["id"]


async def test_create_exercise_given_reused_fork_and_resent_new_uuid_will_not_overwrite_later_edit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-001：已有 Fork 時以新 client_uuid 撞名建立，Fork 要換成新鍵；之後重送同一個新鍵不得再覆寫期間的編輯。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))
    key_a, key_b = "b6f1c8e2-6b1a-4c1a-9f1a-0000000000a1", "b6f1c8e2-6b1a-4c1a-9f1a-0000000000b2"
    base = {"name": "換鍵測試動作", "part": "測試部位", "exercise_type": None}

    first = _success_data(
        await async_client.post(_BASE + "/", headers=headers, json={**base, "description": "v1", "client_uuid": key_a})
    )
    reused_payload = {**base, "description": "v2", "client_uuid": key_b}
    reused = _success_data(await async_client.post(_BASE + "/", headers=headers, json=reused_payload))
    assert reused["id"] == first["id"]
    assert reused["client_uuid"] == key_b
    assert reused["description"] == "v2"

    edited = await async_client.patch(
        f"{_BASE}/{first['id']}", headers=headers, json={"description": "另一台裝置的編輯"}
    )
    assert edited.status_code == 200
    replay = _success_data(await async_client.post(_BASE + "/", headers=headers, json=reused_payload))

    assert replay["id"] == first["id"]
    assert replay["description"] == "另一台裝置的編輯"


async def test_update_exercise_given_duplicate_root_key_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    first_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    second_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    first_headers = auth_headers(await async_login(async_client, first_user))
    second_headers = auth_headers(await async_login(async_client, second_user))
    # 名稱重複衝突檢查只套用在「公開根項目」上（見 update_exercise 的 exercise.is_public 判斷），
    # _create_collision_exercise 回傳的是各自的私人 fork，這裡要用 parent_id 找回各自的公開根項目。
    first = await _create_collision_exercise(async_client, first_headers, name="Exercise Global PATCH甲")
    second = await _create_collision_exercise(async_client, second_headers, name="Exercise Global PATCH乙")

    response = await async_client.patch(
        f"{_BASE}/{second['parent_id']}",
        headers=second_headers,
        json={"name": "exercise global patch甲", "part": "碰撞部位"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    rows = [
        _success_data(await async_client.get(f"{_BASE}/{first['parent_id']}", headers=first_headers)),
        _success_data(await async_client.get(f"{_BASE}/{second['parent_id']}", headers=second_headers)),
    ]
    assert [row["name"] for row in rows] == ["Exercise Global PATCH甲", "Exercise Global PATCH乙"]


async def test_create_exercise_given_other_creator_same_public_identity_will_fork_shared_root(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """建立即分支：不同使用者手打同名同部位的動作時，第二個使用者會 fork 第一個人建立的公開根項目，
    而不是回 409——回傳的是第二個使用者自己的私人 fork。"""
    first_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    second_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    first_headers = auth_headers(await async_login(async_client, first_user))
    second_headers = auth_headers(await async_login(async_client, second_user))
    first = await _create_collision_exercise(async_client, first_headers, name="Global Public Exercise")

    response = await async_client.post(
        _BASE + "/",
        headers=second_headers,
        json={"name": "global public exercise", "part": "碰撞部位", "exercise_type": "另一類型"},
    )

    second = _success_data(response)
    assert second["id"] != first["id"]
    assert second["parent_id"] == first["parent_id"]
    assert (second["is_public"], second["creator_id"]) == (False, second_user.user_id)


async def test_delete_public_exercise_given_existing_fork_will_tombstone_source_and_preserve_lineage(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    consumer = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    consumer_headers = auth_headers(await async_login(async_client, consumer))
    # _create_collision_exercise 回傳的是 creator 自己的私人 fork；source_root_id（parent_id）才是
    # 真正要被 consumer 訓練紀錄引用、之後要被刪除測試 tombstone 行為的公開根項目。
    source = await _create_collision_exercise(async_client, creator_headers, name="Tombstone Public Exercise")
    source_root_id = source["parent_id"]
    workout = _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=consumer_headers,
            json={"start_time": "2026-07-19T12:00:00+08:00", "sets": [{"exercise_id": source_root_id, "reps": 8}]},
        )
    )

    await _delete_exercise(async_client, creator_headers, source_root_id)

    await _assert_exercise_is_missing(async_client, creator_headers, source_root_id)
    fork_id = workout["sets"][0]["exercise_id"]
    fork = _success_data(await async_client.get(f"{_BASE}/{fork_id}", headers=consumer_headers))
    assert (fork["is_public"], fork["parent_id"]) == (False, source_root_id)
    replacement = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=consumer_headers,
            json={"name": "tombstone public exercise", "part": "碰撞部位", "exercise_type": "替代類型"},
        )
    )
    assert replacement["parent_id"] != source_root_id


async def test_exercise_search_scope_given_public_and_private_fork_will_match_canonical_sets(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    # 建立即分支：owner 建立自己的動作時也會立刻自動 fork 一份給自己，
    # 所以 owner 名下這時已經有一筆私人項目（own_fork_id），不是等到後面訓練紀錄別人的動作才有。
    own_root_id, own_fork_id = await _create_scope_exercise(async_client, owner_headers, "Scope契約動作自建")
    source_root_id, _source_fork_id = await _create_scope_exercise(async_client, other_headers, "Scope契約動作來源")
    workout = _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=owner_headers,
            json={
                "title": "Scope契約訓練",
                "start_time": "2026-07-19T12:00:00+08:00",
                "sets": [{"exercise_id": source_root_id, "reps": 10}],
            },
        )
    )
    fork_id = workout["sets"][0]["exercise_id"]

    all_ids = await _search_exercise_scope(async_client, owner_headers, "all")
    mine_ids = await _search_exercise_scope(async_client, owner_headers, "mine")
    smart_ids = await _search_exercise_scope(async_client, owner_headers, "smart")
    omitted_ids = await _search_exercise_scope(async_client, owner_headers, None)

    # all：所有公開項目 ∪ owner 自己的私人項目（own_fork_id／fork_id），不做 Fork 排除。
    assert all_ids == omitted_ids == {own_root_id, source_root_id, own_fork_id, fork_id}
    assert mine_ids == {own_fork_id, fork_id}
    # own_root_id 已經被 owner 自己 fork 過（own_fork_id），所以不再出現在 smart 的 valid_public 那一半。
    assert smart_ids == {own_fork_id, fork_id}


async def test_exercise_search_scope_given_own_unforked_public_root_will_include_it_in_mine_and_smart(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """mine 包含自己建立且尚未被自己 Fork 的 Public root；all 為 Public ∪ 自己的 Private。"""
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    own_root_id, own_fork_id = await _create_scope_exercise(async_client, owner_headers, "Scope契約動作未分支")
    other_root_id, other_fork_id = await _create_scope_exercise(async_client, other_headers, "Scope契約動作他人")
    deleted = await async_client.delete(f"{_BASE}/{own_fork_id}", headers=owner_headers)
    assert deleted.status_code == 200

    all_ids = await _search_exercise_scope(async_client, owner_headers, "all")
    mine_ids = await _search_exercise_scope(async_client, owner_headers, "mine")
    smart_ids = await _search_exercise_scope(async_client, owner_headers, "smart")

    assert all_ids == {own_root_id, other_root_id}
    assert mine_ids == {own_root_id}
    assert smart_ids == {own_root_id, other_root_id}
    assert other_fork_id not in all_ids | mine_ids | smart_ids


async def test_exercise_search_given_keyword_matches_exercise_type_will_return_it(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """keyword 同時比對名稱、部位與動作類型。"""
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    headers = auth_headers(await async_login(async_client, owner))
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"name": "類型搜尋動作", "part": "背", "exercise_type": "獨特器材類型"},
        )
    )

    data = _success_data(await async_client.get(_BASE + "/", headers=headers, params={"keyword": "獨特器材"}))

    assert created["id"] in {item["id"] for item in data["items"]}


async def test_exercise_fork_given_root_wiki_edit_and_fork_deleted_will_keep_scalars_and_workout_history(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """已建立的 Fork 不隨 Public root 的 Wiki 修改變動；被 WorkoutSet 引用的 Fork 刪除後改為軟刪，歷史仍可讀。"""
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    athlete = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    athlete_headers = auth_headers(await async_login(async_client, athlete))
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=creator_headers,
            json={"name": "歷史保留硬舉", "part": "腿", "exercise_type": "槓鈴", "description": "原始說明"},
        )
    )
    root_id = created["parent_id"]
    workout = _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=athlete_headers,
            json={
                "title": "硬舉日",
                "start_time": "2026-07-19T12:00:00+08:00",
                "sets": [{"exercise_id": root_id, "reps": 5}],
            },
        )
    )
    fork_id = workout["sets"][0]["exercise_id"]

    wiki = await async_client.patch(
        f"{_BASE}/{root_id}", headers=creator_headers, json={"exercise_type": "壺鈴", "description": "Wiki 新說明"}
    )
    fork = _success_data(await async_client.get(f"{_BASE}/{fork_id}", headers=athlete_headers))
    deleted = await async_client.delete(f"{_BASE}/{fork_id}", headers=athlete_headers)
    history = _success_data(await async_client.get(f"/v1/workout-logs/{workout['id']}", headers=athlete_headers))

    assert wiki.status_code == 200
    assert (fork["name"], fork["part"], fork["exercise_type"], fork["description"]) == (
        "歷史保留硬舉",
        "腿",
        "槓鈴",
        "原始說明",
    )
    assert deleted.status_code == 200
    assert (await async_client.get(f"{_BASE}/{fork_id}", headers=athlete_headers)).status_code == 404
    assert [(s["exercise_id"], s["exercise_name"]) for s in history["sets"]] == [(fork_id, "歷史保留硬舉")]


async def test_public_exercise_given_other_user_will_wiki_edit_but_not_delete_and_workout_will_fork(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    editor = await api_user_factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    editor_headers = auth_headers(await async_login(async_client, editor))
    source_id, _creator_fork_id = await _create_scope_exercise(async_client, creator_headers, "Wiki協作動作")

    edited = _success_data(
        await async_client.patch(
            f"{_BASE}/{source_id}",
            headers=editor_headers,
            json={"description": "由其他User共同維護"},
        )
    )
    rejected_delete = await async_client.delete(f"{_BASE}/{source_id}", headers=editor_headers)
    workout = _success_data(
        await async_client.post(
            "/v1/workout-logs/",
            headers=editor_headers,
            json={"start_time": "2026-07-19T12:00:00+08:00", "sets": [{"exercise_id": source_id, "reps": 8}]},
        )
    )
    fork_id = workout["sets"][0]["exercise_id"]
    fork = _success_data(await async_client.get(f"{_BASE}/{fork_id}", headers=editor_headers))

    assert (edited["id"], edited["creator_id"], edited["parent_id"]) == (source_id, creator.user_id, None)
    assert edited["description"] == "由其他User共同維護"
    assert rejected_delete.status_code == 403
    assert rejected_delete.json()["code"] == "AUTH_ACCESS_DENIED"
    assert fork["is_public"] is False
    assert (fork["creator_id"], fork["parent_id"]) == (editor.user_id, source_id)


async def test_catalog_search_openapi_given_catalog_route_will_document_runtime_scope_and_exercise_sort(
    async_client: AsyncClient,
) -> None:
    paths = (await async_client.get("/openapi.json")).json()["paths"]
    food_description = paths["/v1/food-items/"]["get"]["description"]
    exercise_description = paths["/v1/exercises/"]["get"]["description"]
    exercise_create = paths["/v1/exercises/"]["post"]["description"]
    exercise_update = paths["/v1/exercises/{exercise_id}"]["patch"]["description"]

    assert "`all` (預設)" in food_description and "`mine`" in food_description
    assert "`all` (預設)" in exercise_description and "`mine`" in exercise_description
    assert "`exercise_type`" in exercise_description
    assert "`type` (動作類型)" not in exercise_description
    assert "建立 Workout Log" in exercise_create and "修改時" not in exercise_create
    assert "Wiki" in exercise_update and "僅能修改" not in exercise_update
    assert "409" in paths["/v1/exercises/{exercise_id}"]["patch"]["responses"]


async def _create_collision_exercise(client: AsyncClient, headers: dict[str, str], name: str) -> dict[str, Any]:
    return _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "part": "碰撞部位", "exercise_type": "碰撞類型"},
        )
    )


async def _create_scope_exercise(client: AsyncClient, headers: dict[str, str], name: str) -> tuple[int, int]:
    """建立即分支：回傳 (公開根項目 id, 建立者自己的私人 fork id)。"""
    data = _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "part": "Scope部位", "exercise_type": "Scope類型"},
        )
    )
    fork_id, root_id = data["id"], data["parent_id"]
    assert isinstance(fork_id, int) and isinstance(root_id, int)
    return root_id, fork_id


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
    # 建立即分支：回傳的是使用者自己的私人 fork，不是公開根項目本身；parent_id 指向那個根項目。
    assert isinstance(data["parent_id"], int) and data["parent_id"] > 0
    _assert_exercise_contract(
        data,
        exercise_id=data["id"],
        creator_id=creator_id,
        description="基礎胸部訓練",
        is_public=False,
        parent_id=data["parent_id"],
    )
    return data


async def _assert_exercise_is_listed(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
    parent_id: int,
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
        is_public=False,
        parent_id=parent_id,
    )


async def _assert_exercise_detail(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
    description: str,
    parent_id: int,
) -> None:
    response = await client.get(f"{_BASE}/{exercise_id}", headers=headers)
    _assert_exercise_contract(
        _success_data(response),
        exercise_id=exercise_id,
        creator_id=creator_id,
        description=description,
        is_public=False,
        parent_id=parent_id,
    )


async def _update_exercise(
    client: AsyncClient,
    headers: dict[str, str],
    exercise_id: int,
    creator_id: int,
    parent_id: int,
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
        is_public=False,
        parent_id=parent_id,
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
    is_public: bool,
    parent_id: int | None,
) -> None:
    remaining = dict(data)
    client_uuid = remaining.pop("client_uuid", None)
    updated_at = remaining.pop("updated_at", None)
    assert UUID(client_uuid)
    assert updated_at
    assert remaining == {
        "id": exercise_id,
        "name": _EXERCISE_NAME,
        "part": "胸",
        "exercise_type": "槓鈴",
        "description": description,
        "is_public": is_public,
        "creator_id": creator_id,
        "parent_id": parent_id,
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
