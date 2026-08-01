from __future__ import annotations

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
_LIST_PARAMS = {"scope": "all", "keyword": _FOOD_NAME, "sort_by": "created_at", "order": "asc"}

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


async def test_sync_food_items_given_since_cursor_will_return_only_newer_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """
    注意：不像 BodyMetricLog 一律軟刪除，FoodItem 未被任何人 Fork 過的 root 是硬刪除（見 delete_food），
    硬刪除的列直接從資料表消失，sync 端點無從得知也無需回報 tombstone，因此這裡不驗證刪除路徑。
    軟刪除只發生在「公開且已被 Fork」的情境，需要額外的 Fork 設置，交給 DietLog 的 Fork 情境測試覆蓋。
    """
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    headers = auth_headers(await async_login(async_client, credentials))

    initial = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert initial == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}

    created = await _create_food_item(async_client, headers, creator_id=credentials.user_id)

    first_sync = _success_data(await async_client.get(_BASE + "/sync", headers=headers))
    assert first_sync["total"] == 1
    synced_item = first_sync["items"][0]
    assert synced_item["id"] == created["id"]
    assert synced_item["client_uuid"] == created["client_uuid"]
    assert synced_item["deleted_at"] is None
    cursor = synced_item["updated_at"]

    caught_up = _success_data(await async_client.get(_BASE + "/sync", headers=headers, params={"since": cursor}))
    assert caught_up == {"items": [], "total": 0, "page": 1, "per_page": 100, "total_pages": 0}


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
    assert created["id"] in {item["id"] for item in other_sync["items"]}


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
    first = await _create_collision_food(async_client, first_headers, name="Food Global PATCH甲")
    second = await _create_collision_food(async_client, second_headers, name="Food Global PATCH乙")

    response = await async_client.patch(
        f"{_BASE}/{second['id']}",
        headers=second_headers,
        json={"name": "food global patch甲", "brand": "food patch碰撞品牌"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"
    rows = [
        _success_data(await async_client.get(f"{_BASE}/{first['id']}", headers=first_headers)),
        _success_data(await async_client.get(f"{_BASE}/{second['id']}", headers=second_headers)),
    ]
    assert [row["name"] for row in rows] == ["Food Global PATCH甲", "Food Global PATCH乙"]


async def test_create_food_item_given_other_creator_same_public_identity_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    first_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    second_user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    first_headers = auth_headers(await async_login(async_client, first_user))
    second_headers = auth_headers(await async_login(async_client, second_user))
    await _create_collision_food(async_client, first_headers, name="Global Public Food")

    response = await async_client.post(
        _BASE + "/",
        headers=second_headers,
        json=_collision_food_payload("global public food", brand="food patch碰撞品牌"),
    )

    assert response.status_code == 409
    assert response.json()["code"] == "RES_CONFLICT"


async def test_update_food_given_already_hard_deleted_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-SP2-B01-05：unused Public root 被 hard DELETE 後 PATCH 應鎖定 active-only 查詢直接回 404，不可 500。"""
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
    source = await _create_collision_food(async_client, creator_headers, name="Tombstone Public Food")
    log = _success_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=consumer_headers,
            json={"food_item_id": source["id"], "serving_count": 1, "meal_type": "lunch"},
        )
    )

    await _delete_food_item(async_client, creator_headers, source["id"])

    await _assert_food_item_is_missing(async_client, creator_headers, source["id"])
    fork = _success_data(await async_client.get(f"{_BASE}/{log['food_item_id']}", headers=consumer_headers))
    assert (fork["is_public"], fork["parent_id"]) == (False, source["id"])
    replacement = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=consumer_headers,
            json=_collision_food_payload("tombstone public food", brand="food patch碰撞品牌"),
        )
    )
    assert replacement["id"] != source["id"]


async def test_food_search_scope_given_public_and_private_fork_will_match_canonical_sets(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    own_public_id = await _create_scope_food(async_client, owner_headers, "Scope契約食物自建")
    source_id = await _create_scope_food(async_client, other_headers, "Scope契約食物來源")
    log = _success_data(
        await async_client.post(
            "/v1/diet-logs/",
            headers=owner_headers,
            json={
                "food_item_id": source_id,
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

    assert all_ids == omitted_ids == {own_public_id, source_id}
    assert mine_ids == {fork_id}
    assert smart_ids == {own_public_id, fork_id}


async def test_food_update_given_public_and_private_will_apply_wiki_and_owner_permissions(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    creator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    collaborator = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    creator_headers = auth_headers(await async_login(async_client, creator))
    collaborator_headers = auth_headers(await async_login(async_client, collaborator))
    public_id = await _create_scope_food(async_client, creator_headers, "Wiki契約食物")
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
    assert private_denied.status_code == 403
    assert private_update["creator_id"] == collaborator.user_id and private_update["description"] == "私人更新"


async def test_food_update_openapi_will_document_wiki_and_automatic_fork_contract(async_client: AsyncClient) -> None:
    description = (await async_client.get("/openapi.json")).json()["paths"][f"{_BASE}/{{food_id}}"]["patch"][
        "description"
    ]

    assert "Wiki 協作模式" in description
    assert "Private FoodItem / Fork" in description
    assert "建立 DietLog 時自動產生" in description
    assert "應先執行 Fork 操作" not in description


async def test_food_delete_openapi_will_document_tombstone_contract_not_permanent_delete(
    async_client: AsyncClient,
) -> None:
    """generated OpenAPI 不可再承諾一律永久刪除，須明定公版有 Fork 時改為 tombstone。"""
    description = (await async_client.get("/openapi.json")).json()["paths"][f"{_BASE}/{{food_id}}"]["delete"][
        "description"
    ]

    assert "永久刪除食物資料" not in description
    assert "Soft Delete" in description
    assert "parent_id" in description


async def _create_scope_food(client: AsyncClient, headers: dict[str, str], name: str) -> int:
    data = _success_data(
        await client.post(
            _BASE + "/",
            headers=headers,
            json={"name": name, "calories": 1, "protein": 1, "fat": 1, "carbohydrates": 1},
        )
    )
    food_id = data["id"]
    assert isinstance(food_id, int)
    return food_id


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
    assert _strip_sync_meta(data) == _food_item_contract(data["id"], creator_id, 165.0, _INITIAL_DESCRIPTION)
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
) -> None:
    response = await client.get(_BASE + "/", headers=headers, params=_LIST_PARAMS)
    data = _success_data(response)
    data["items"] = [_strip_sync_meta(item) for item in data["items"]]
    assert data == {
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
    assert _strip_sync_meta(_success_data(response)) == _food_item_contract(food_id, creator_id, calories, description)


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
    assert _strip_sync_meta(_success_data(response)) == _food_item_contract(
        food_id, creator_id, 160.0, _UPDATED_DESCRIPTION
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
