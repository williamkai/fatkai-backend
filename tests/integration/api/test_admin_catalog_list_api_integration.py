from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_ADMIN_FOOD_ITEMS = f"{settings.API_V1_STR}/admin/food-items/"
_ADMIN_EXERCISES = f"{settings.API_V1_STR}/admin/exercises/"
_FOOD_ITEMS = f"{settings.API_V1_STR}/food-items/"
_DIET_LOGS = f"{settings.API_V1_STR}/diet-logs/"
_EXERCISES = f"{settings.API_V1_STR}/exercises/"
_WORKOUT_LOGS = f"{settings.API_V1_STR}/workout-logs/"
_FOOD_MAIN_NAME = "Admin 清單食物 B"
_FOOD_EXTRA_NAME = "Admin 清單食物 A"
_EXERCISE_MAIN_NAME = "Admin 清單動作 B"
_EXERCISE_EXTRA_NAME = "Admin 清單動作 A"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class CatalogScenario:
    admin_headers: dict[str, str]
    public_creator_headers: dict[str, str]
    private_creator_headers: dict[str, str]
    public_creator_id: int
    private_creator_id: int
    public_id: int
    """公開根項目 id。"""
    public_creator_fork_id: int
    """建立即分支：public_creator 建立 public_id 時，系統立刻自動幫他自己 fork 的那一筆。"""
    private_id: int
    extra_public_id: int


async def test_list_admin_food_items_given_regular_user_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_ADMIN_FOOD_ITEMS, headers=headers)

    _assert_app_error(response, 403, "AUTH_ACCESS_DENIED", "權限不足：需要管理員權限")


async def test_list_admin_food_items_given_public_root_and_private_fork_will_enumerate_all_users_data(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_food_catalog(async_client, api_user_factory)

    response = await async_client.get(
        _ADMIN_FOOD_ITEMS,
        headers=scenario.admin_headers,
        params={"keyword": _FOOD_MAIN_NAME, "sort_by": "created_at", "order": "asc"},
    )

    data, items = _page_data(response)
    items_by_id = {_item_id(item): item for item in items}
    # 建立即分支：public_creator 建立食物當下也會立刻自動 fork 一份給自己，所以這裡是 3 筆而不是 2 筆
    # （公開根項目 + public_creator 自己的 fork + private_creator 因 diet-log 產生的 fork）。
    _assert_page_metadata(data, total=3, page=1, per_page=20, total_pages=1)
    assert set(items_by_id) == {scenario.public_id, scenario.public_creator_fork_id, scenario.private_id}
    public_item = items_by_id[scenario.public_id]
    public_creator_fork_item = items_by_id[scenario.public_creator_fork_id]
    private_item = items_by_id[scenario.private_id]
    assert (public_item["is_public"], public_item["creator_id"], public_item["parent_id"]) == (
        True,
        scenario.public_creator_id,
        None,
    )
    assert (
        public_creator_fork_item["is_public"],
        public_creator_fork_item["creator_id"],
        public_creator_fork_item["parent_id"],
    ) == (False, scenario.public_creator_id, scenario.public_id)
    assert (private_item["is_public"], private_item["creator_id"], private_item["parent_id"]) == (
        False,
        scenario.private_creator_id,
        scenario.public_id,
    )


async def test_filter_admin_food_items_given_visibility_will_return_matching_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_food_catalog(async_client, api_user_factory)

    public = await _get_catalog_items(
        async_client,
        _ADMIN_FOOD_ITEMS,
        scenario.admin_headers,
        {"keyword": _FOOD_MAIN_NAME, "is_public": True},
    )
    private = await _get_catalog_items(
        async_client,
        _ADMIN_FOOD_ITEMS,
        scenario.admin_headers,
        {"keyword": _FOOD_MAIN_NAME, "is_public": False},
    )

    assert [_item_id(item) for item in public] == [scenario.public_id]
    # 建立即分支：is_public=False 現在會同時比對到 public_creator 自己的 fork 與 private_creator 的 fork。
    assert {_item_id(item) for item in private} == {scenario.public_creator_fork_id, scenario.private_id}


async def test_filter_admin_food_items_given_creator_id_will_return_that_users_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_food_catalog(async_client, api_user_factory)

    items = await _get_catalog_items(
        async_client,
        _ADMIN_FOOD_ITEMS,
        scenario.admin_headers,
        {"creator_id": scenario.private_creator_id},
    )

    assert [_item_id(item) for item in items] == [scenario.private_id]
    assert all(item["creator_id"] == scenario.private_creator_id for item in items)


async def test_paginate_admin_food_items_given_name_desc_order_will_return_requested_page(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_food_catalog(async_client, api_user_factory)

    # 建立即分支：MAIN／EXTRA 兩個名字家族現在各多一筆 public_creator 自己的 fork，
    # 符合關鍵字的總筆數從 3 變成 5；name desc 排序下 EXTRA 根項目落在最後一頁（第 5 頁）。
    response = await async_client.get(
        _ADMIN_FOOD_ITEMS,
        headers=scenario.admin_headers,
        params={"keyword": "Admin 清單食物", "page": 5, "per_page": 1, "sort_by": "name", "order": "desc"},
    )

    data, items = _page_data(response)
    _assert_page_metadata(data, total=5, page=5, per_page=1, total_pages=5)
    assert [_item_id(item) for item in items] == [scenario.extra_public_id]
    assert items[0]["name"] == _FOOD_EXTRA_NAME


async def test_list_admin_exercises_given_regular_user_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(_ADMIN_EXERCISES, headers=headers)

    _assert_app_error(response, 403, "AUTH_ACCESS_DENIED", "權限不足：需要管理員權限")


async def test_list_admin_exercises_given_public_root_and_private_fork_will_enumerate_all_users_data(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_exercise_catalog(async_client, api_user_factory)

    response = await async_client.get(
        _ADMIN_EXERCISES,
        headers=scenario.admin_headers,
        params={"keyword": _EXERCISE_MAIN_NAME, "sort_by": "created_at", "order": "asc"},
    )

    data, items = _page_data(response)
    items_by_id = {_item_id(item): item for item in items}
    # 建立即分支：public_creator 建立動作當下也會立刻自動 fork 一份給自己，所以這裡是 3 筆而不是 2 筆
    # （公開根項目 + public_creator 自己的 fork + private_creator 因訓練紀錄產生的 fork）。
    _assert_page_metadata(data, total=3, page=1, per_page=20, total_pages=1)
    assert set(items_by_id) == {scenario.public_id, scenario.public_creator_fork_id, scenario.private_id}
    public_item = items_by_id[scenario.public_id]
    public_creator_fork_item = items_by_id[scenario.public_creator_fork_id]
    private_item = items_by_id[scenario.private_id]
    assert (public_item["is_public"], public_item["creator_id"], public_item["parent_id"]) == (
        True,
        scenario.public_creator_id,
        None,
    )
    assert (
        public_creator_fork_item["is_public"],
        public_creator_fork_item["creator_id"],
        public_creator_fork_item["parent_id"],
    ) == (False, scenario.public_creator_id, scenario.public_id)
    assert (private_item["is_public"], private_item["creator_id"], private_item["parent_id"]) == (
        False,
        scenario.private_creator_id,
        scenario.public_id,
    )


async def test_filter_admin_exercises_given_visibility_will_return_matching_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_exercise_catalog(async_client, api_user_factory)

    public = await _get_catalog_items(
        async_client,
        _ADMIN_EXERCISES,
        scenario.admin_headers,
        {"keyword": _EXERCISE_MAIN_NAME, "is_public": True},
    )
    private = await _get_catalog_items(
        async_client,
        _ADMIN_EXERCISES,
        scenario.admin_headers,
        {"keyword": _EXERCISE_MAIN_NAME, "is_public": False},
    )

    assert [_item_id(item) for item in public] == [scenario.public_id]
    # 建立即分支：is_public=False 現在會同時比對到 public_creator 自己的 fork 與 private_creator 的 fork。
    assert {_item_id(item) for item in private} == {scenario.public_creator_fork_id, scenario.private_id}


async def test_filter_admin_exercises_given_creator_id_will_return_that_users_items(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_exercise_catalog(async_client, api_user_factory)

    items = await _get_catalog_items(
        async_client,
        _ADMIN_EXERCISES,
        scenario.admin_headers,
        {"creator_id": scenario.private_creator_id},
    )

    assert [_item_id(item) for item in items] == [scenario.private_id]
    assert all(item["creator_id"] == scenario.private_creator_id for item in items)


async def test_paginate_admin_exercises_given_name_desc_order_will_return_requested_page(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_exercise_catalog(async_client, api_user_factory)

    # 建立即分支：MAIN／EXTRA 兩個名字家族現在各多一筆 public_creator 自己的 fork，
    # 符合關鍵字的總筆數從 3 變成 5；name desc 排序下 EXTRA 根項目落在最後一頁（第 5 頁）。
    response = await async_client.get(
        _ADMIN_EXERCISES,
        headers=scenario.admin_headers,
        params={"keyword": "Admin 清單動作", "page": 5, "per_page": 1, "sort_by": "name", "order": "desc"},
    )

    data, items = _page_data(response)
    _assert_page_metadata(data, total=5, page=5, per_page=1, total_pages=5)
    assert [_item_id(item) for item in items] == [scenario.extra_public_id]
    assert items[0]["name"] == _EXERCISE_EXTRA_NAME


async def test_list_admin_exercises_given_soft_deleted_private_fork_will_exclude_deleted_item(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    scenario = await _arrange_exercise_catalog(async_client, api_user_factory)
    deleted = await async_client.delete(
        f"{_EXERCISES}{scenario.private_id}",
        headers=scenario.private_creator_headers,
    )
    assert _success_data(deleted) is True

    response = await async_client.get(
        _ADMIN_EXERCISES,
        headers=scenario.admin_headers,
        params={"is_public": False, "creator_id": scenario.private_creator_id},
    )

    data, items = _page_data(response)
    _assert_page_metadata(data, total=0, page=1, per_page=20, total_pages=0)
    assert items == []


@pytest.mark.parametrize("endpoint", [_ADMIN_FOOD_ITEMS, _ADMIN_EXERCISES])
async def test_filter_admin_catalog_given_non_positive_creator_id_will_return_validation_error(
    async_client: AsyncClient,
    endpoint: str,
) -> None:
    headers = await _admin_headers(async_client)

    response = await async_client.get(endpoint, headers=headers, params={"creator_id": 0})

    assert response.status_code == 422
    body = _json_object(response)
    assert body["result"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert "creator_id" in cast(str, body["message"])


async def _arrange_food_catalog(client: AsyncClient, factory: ApiUserFactory) -> CatalogScenario:
    admin_headers = await _admin_headers(client)
    public_creator = await factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB}))
    private_creator = await factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    public_headers = auth_headers(await async_login(client, public_creator))
    private_headers = auth_headers(await async_login(client, private_creator))
    public_item = _object_data(
        await client.post(_FOOD_ITEMS, headers=public_headers, json=_food_payload(_FOOD_MAIN_NAME))
    )
    # 建立即分支：POST 回傳的是 public_creator 自己的私人 fork，parent_id 才是公開根項目。
    public_id = _required_int(public_item, "parent_id")
    public_creator_fork_id = _required_int(public_item, "id")
    diet_log = _object_data(
        await client.post(
            _DIET_LOGS,
            headers=private_headers,
            json={"food_item_id": public_id, "serving_count": 1, "meal_type": "lunch"},
        )
    )
    extra = _object_data(await client.post(_FOOD_ITEMS, headers=public_headers, json=_food_payload(_FOOD_EXTRA_NAME)))
    return CatalogScenario(
        admin_headers=admin_headers,
        public_creator_headers=public_headers,
        private_creator_headers=private_headers,
        public_creator_id=public_creator.user_id,
        private_creator_id=private_creator.user_id,
        public_id=public_id,
        public_creator_fork_id=public_creator_fork_id,
        private_id=_required_int(diet_log, "food_item_id"),
        extra_public_id=_required_int(extra, "parent_id"),
    )


async def _arrange_exercise_catalog(client: AsyncClient, factory: ApiUserFactory) -> CatalogScenario:
    admin_headers = await _admin_headers(client)
    public_creator = await factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB}))
    private_creator = await factory.create(module_codes=frozenset({ModuleCode.EXERCISE_LIB, ModuleCode.WORKOUT_LOG}))
    public_headers = auth_headers(await async_login(client, public_creator))
    private_headers = auth_headers(await async_login(client, private_creator))
    public_item = _object_data(
        await client.post(_EXERCISES, headers=public_headers, json=_exercise_payload(_EXERCISE_MAIN_NAME))
    )
    # 建立即分支：POST 回傳的是 public_creator 自己的私人 fork，parent_id 才是公開根項目。
    public_id = _required_int(public_item, "parent_id")
    public_creator_fork_id = _required_int(public_item, "id")
    workout = _object_data(
        await client.post(
            _WORKOUT_LOGS,
            headers=private_headers,
            json={
                "title": "Admin 清單 Fork 測試",
                "start_time": "2026-07-16T01:00:00Z",
                "sets": [{"exercise_id": public_id, "reps": 5, "weight": 100}],
            },
        )
    )
    extra = _object_data(
        await client.post(_EXERCISES, headers=public_headers, json=_exercise_payload(_EXERCISE_EXTRA_NAME))
    )
    return CatalogScenario(
        admin_headers=admin_headers,
        public_creator_headers=public_headers,
        private_creator_headers=private_headers,
        public_creator_id=public_creator.user_id,
        private_creator_id=private_creator.user_id,
        public_id=public_id,
        public_creator_fork_id=public_creator_fork_id,
        private_id=_workout_exercise_id(workout),
        extra_public_id=_required_int(extra, "parent_id"),
    )


async def _get_catalog_items(
    client: AsyncClient,
    endpoint: str,
    headers: dict[str, str],
    params: dict[str, str | int | float | bool],
) -> list[dict[str, Any]]:
    _, items = _page_data(await client.get(endpoint, headers=headers, params=params))
    return items


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)


def _food_payload(name: str) -> dict[str, object]:
    return {
        "name": name,
        "brand": "Fatkai",
        "serving_amount": 100,
        "serving_unit": "g",
        "total_servings": 1,
        "calories": 165,
        "protein": 31,
        "fat": 3.6,
        "carbohydrates": 0,
    }


def _exercise_payload(name: str) -> dict[str, object]:
    return {
        "name": name,
        "part": "腿",
        "exercise_type": "槓鈴",
        "description": "Admin 清單測試動作",
    }


def _workout_exercise_id(workout: dict[str, Any]) -> int:
    sets = workout.get("sets")
    assert isinstance(sets, list) and len(sets) == 1
    workout_set = sets[0]
    assert isinstance(workout_set, dict)
    return _required_int(cast(dict[str, Any], workout_set), "exercise_id")


def _page_data(response: Response) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = _object_data(response)
    items = data.get("items")
    assert isinstance(items, list)
    assert all(isinstance(item, dict) for item in items)
    return cast(dict[str, Any], data), cast(list[dict[str, Any]], items)


def _assert_page_metadata(
    data: dict[str, Any],
    *,
    total: int,
    page: int,
    per_page: int,
    total_pages: int,
) -> None:
    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def _object_data(response: Response) -> dict[str, Any]:
    data = _success_data(response)
    assert isinstance(data, dict)
    return cast(dict[str, Any], data)


def _success_data(response: Response) -> object:
    assert response.status_code == 200
    body = _json_object(response)
    data = body.get("data")
    assert body == {"result": True, "code": "SUCCESS", "message": "Success", "data": data}
    return data


def _assert_app_error(response: Response, status_code: int, code: str, message: str) -> None:
    assert response.status_code == status_code
    assert _json_object(response) == {
        "result": False,
        "code": code,
        "message": message,
        "data": None,
    }


def _json_object(response: Response) -> dict[str, object]:
    body: object = response.json()
    assert isinstance(body, dict)
    assert all(isinstance(key, str) for key in body)
    return cast(dict[str, object], body)


def _required_int(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    assert isinstance(value, int) and not isinstance(value, bool)
    return value


def _item_id(item: dict[str, Any]) -> int:
    return _required_int(item, "id")
