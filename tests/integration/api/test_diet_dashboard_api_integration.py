from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/diet-logs/dashboard"
_PARAMS = {"target_date": "2026-06-01"}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_get_diet_dashboard_given_only_body_metric_module_will_require_diet_log_module(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.BODY_METRIC}))
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE, headers=auth_headers(token), params=_PARAMS)

    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 DIET_LOG 模組的權限",
        "data": None,
    }


async def test_get_diet_dashboard_given_only_diet_log_module_will_require_body_metric_module(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG}))
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE, headers=auth_headers(token), params=_PARAMS)

    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 BODY_METRIC 模組的權限",
        "data": None,
    }


async def test_get_diet_dashboard_given_required_modules_and_no_records_will_return_empty_dashboard(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC}))
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE, headers=auth_headers(token), params=_PARAMS)

    assert response.status_code == 200
    assert response.json() == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
        "data": {
            "target_date": "2026-06-01",
            "meal_groups": [],
            "macro_ratio": {
                "protein_calories": 0.0,
                "fat_calories": 0.0,
                "carbs_calories": 0.0,
                "protein_ratio": 0.0,
                "fat_ratio": 0.0,
                "carbs_ratio": 0.0,
            },
            "nutrition_target_comparison": None,
        },
    }


async def test_diet_dashboard_openapi_given_nutrition_target_comparison_will_not_describe_tdee(
    async_client: AsyncClient,
) -> None:
    """generated OpenAPI 的 NutritionTargetComparison 描述應對齊 target_calories/tdee 語意，不可仍寫 TDEE。"""
    response = await async_client.get("/openapi.json")

    assert response.status_code == 200
    component = response.json()["components"]["schemas"]["NutritionTargetComparison"]
    assert "TDEE" not in component["description"]
    assert "target_calories" in component["description"]


_FOOD_PAYLOAD: dict[str, object] = {
    "name": "儀表板測試食物",
    "serving_amount": 100.0,
    "serving_unit": "g",
    "total_servings": 1.0,
    "calories": 200.0,
    "protein": 10.0,
    "fat": 5.0,
    "carbohydrates": 30.0,
    "sodium": 100.0,
}
_MODULES = frozenset({ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC, ModuleCode.FOOD_LIB})


async def _create_food(client: AsyncClient, headers: dict[str, str]) -> int:
    response = await client.post("/v1/food-items/", headers=headers, json=_FOOD_PAYLOAD)
    return int(response.json()["data"]["parent_id"])


async def _create_log(
    client: AsyncClient,
    headers: dict[str, str],
    food_id: int,
    *,
    record_at: str,
    meal_type: str,
    servings: float,
) -> dict[str, Any]:
    response = await client.post(
        "/v1/diet-logs/",
        headers=headers,
        json={"food_item_id": food_id, "serving_count": servings, "meal_type": meal_type, "record_at": record_at},
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def test_get_diet_dashboard_given_populated_logs_will_return_only_owner_active_logs_on_taipei_date(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-112：兩位 User、台北午夜界線、active／soft-deleted DietLog；回應只含本人、該台北曆日的有效資料。"""
    owner = await api_user_factory.create(module_codes=_MODULES)
    other = await api_user_factory.create(module_codes=_MODULES)
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    owner_food = await _create_food(async_client, owner_headers)
    other_food = await _create_food(async_client, other_headers)
    # 台北 2026-06-01：00:30（UTC 05-31 16:30）與 12:30（UTC 04:30）都屬於查詢日
    breakfast = await _create_log(
        async_client, owner_headers, owner_food, record_at="2026-05-31T16:30:00Z", meal_type="breakfast", servings=2
    )
    lunch = await _create_log(
        async_client, owner_headers, owner_food, record_at="2026-06-01T04:30:00Z", meal_type="lunch", servings=1
    )
    # 台北 05-31 23:30 與 06-02 00:30 落在查詢日之外；另一筆建立後軟刪除
    for record_at, servings in (("2026-05-31T15:30:00Z", 5), ("2026-06-01T16:30:00Z", 4)):
        await _create_log(
            async_client, owner_headers, owner_food, record_at=record_at, meal_type="dinner", servings=servings
        )
    deleted = await _create_log(
        async_client, owner_headers, owner_food, record_at="2026-06-01T05:00:00Z", meal_type="lunch", servings=3
    )
    await async_client.delete(f"/v1/diet-logs/{deleted['id']}", headers=owner_headers)
    foreign = await _create_log(
        async_client, other_headers, other_food, record_at="2026-06-01T04:30:00Z", meal_type="lunch", servings=7
    )

    response = await async_client.get(_BASE, headers=owner_headers, params=_PARAMS)

    data = response.json()["data"]
    groups = {group["meal_type"]: group for group in data["meal_groups"]}
    assert set(groups) == {"breakfast", "lunch"}
    assert [log["id"] for log in groups["breakfast"]["logs"]] == [breakfast["id"]]
    assert [log["id"] for log in groups["lunch"]["logs"]] == [lunch["id"]]
    assert groups["breakfast"]["total_calories"] == 400.0
    assert groups["lunch"]["total_calories"] == 200.0
    assert foreign["id"] not in {log["id"] for group in data["meal_groups"] for log in group["logs"]}
    macro = data["macro_ratio"]
    assert (macro["protein_calories"], macro["fat_calories"], macro["carbs_calories"]) == (120.0, 135.0, 360.0)
    assert (macro["protein_ratio"], macro["fat_ratio"], macro["carbs_ratio"]) == (19.5, 22.0, 58.5)
