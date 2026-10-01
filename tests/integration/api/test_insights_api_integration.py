from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/insights/energy-balance"
_PARAMS: dict[str, str] = {"start_date": "2026-06-01", "end_date": "2026-06-07"}
_DATES = (
    "2026-06-01",
    "2026-06-02",
    "2026-06-03",
    "2026-06-04",
    "2026-06-05",
    "2026-06-06",
    "2026-06-07",
)

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_get_energy_balance_insights_given_only_body_metric_module_will_require_diet_log_module(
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


async def test_get_energy_balance_insights_given_only_diet_log_module_will_require_body_metric_module(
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


async def test_get_energy_balance_insights_given_required_modules_and_no_records_will_return_insufficient_data(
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
        "data": _expected_empty_insights_data(),
    }


def _expected_empty_insights_data() -> dict[str, object]:
    return {
        "meta": {
            "query_start_date": "2026-06-01",
            "query_end_date": "2026-06-07",
            "effective_start_date": "2026-06-01",
            "effective_end_date": "2026-06-07",
            "effective_calendar_days": 7,
            "diet_recorded_days": 0,
            "diet_imputed_days": 0,
            "diet_coverage_ratio": 0.0,
            "body_record_count": 0,
            "last_body_record_date": None,
            "days_after_last_body": 0,
            "avg_consumed_kcal": None,
            "can_compute_energy": False,
            "can_compare_weight": False,
            "goal_type": "maintain",
        },
        "weight": None,
        "energy": None,
        "reference": None,
        "goal_progress": None,
        "tdee_calibration": None,
        "verdict": {"status": "insufficient_data", "code": "INSUFFICIENT_BODY_METRIC"},
        "daily": [_expected_empty_daily_point(target_date) for target_date in _DATES],
    }


def _expected_empty_daily_point(target_date: str) -> dict[str, object]:
    return {
        "target_date": target_date,
        "consumed_kcal": None,
        "consumed_source": None,
        "target_kcal": None,
        "target_body_record_date": None,
        "is_after_last_body": False,
        "balance_kcal": None,
        "weight_kg": None,
        "projected_weight_kg": None,
        "formula_tdee_kcal": None,
        "bmr_kcal": None,
        "calibrated_target_kcal": None,
    }


_POPULATED_MODULES = frozenset({ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC, ModuleCode.FOOD_LIB})
_FOOD_PAYLOAD: dict[str, object] = {
    "name": "洞察測試食物",
    "serving_amount": 100.0,
    "serving_unit": "g",
    "total_servings": 1.0,
    "calories": 100.0,
    "protein": 10.0,
    "fat": 5.0,
    "carbohydrates": 10.0,
    "sodium": 100.0,
}


async def _seed_insights_user(
    client: AsyncClient, headers: dict[str, str], *, servings_by_day: dict[str, float]
) -> None:
    await client.patch("/v1/users/me", headers=headers, json={"gender": "M", "birthday": "1990-01-01"})
    food_id = int(
        (await client.post("/v1/food-items/", headers=headers, json=_FOOD_PAYLOAD)).json()["data"]["parent_id"]
    )
    for record_date, weight in (("2026-06-01", 70.0), ("2026-06-04", 69.0)):
        created = await client.post(
            "/v1/body-metrics/",
            headers=headers,
            json={"record_date": record_date, "weight": weight, "height": 175.0, "activity_level": "moderate"},
        )
        assert created.status_code == 200, created.text
    for day, servings in servings_by_day.items():
        logged = await client.post(
            "/v1/diet-logs/",
            headers=headers,
            json={
                "food_item_id": food_id,
                "serving_count": servings,
                "meal_type": "lunch",
                "record_at": f"{day}T04:00:00Z",
            },
        )
        assert logged.status_code == 200, logged.text


async def _seed_deleted_log(client: AsyncClient, headers: dict[str, str], *, day: str, servings: float) -> None:
    mine = await client.get("/v1/food-items/", headers=headers, params={"scope": "mine"})
    food_id = int(mine.json()["data"]["items"][0]["id"])
    logged = await client.post(
        "/v1/diet-logs/",
        headers=headers,
        json={
            "food_item_id": food_id,
            "serving_count": servings,
            "meal_type": "dinner",
            "record_at": f"{day}T11:00:00Z",
        },
    )
    assert logged.status_code == 200, logged.text
    deleted = await client.delete(f"/v1/diet-logs/{logged.json()['data']['id']}", headers=headers)
    assert deleted.status_code == 200


async def test_get_energy_balance_insights_given_populated_users_will_use_only_owner_active_data(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-112：兩位 User 各自有 BodyMetric 與 DietLog；回應的攝取、補值與 LOCF 只來自本人有效資料。"""
    owner = await api_user_factory.create(module_codes=_POPULATED_MODULES)
    other = await api_user_factory.create(module_codes=_POPULATED_MODULES)
    owner_headers = auth_headers(await async_login(async_client, owner))
    other_headers = auth_headers(await async_login(async_client, other))
    await _seed_insights_user(async_client, owner_headers, servings_by_day={"2026-06-01": 10.0, "2026-06-03": 20.0})
    await _seed_deleted_log(async_client, owner_headers, day="2026-06-02", servings=3.0)
    await _seed_insights_user(async_client, other_headers, servings_by_day={"2026-06-01": 50.0, "2026-06-02": 50.0})

    response = await async_client.get(_BASE, headers=owner_headers, params=_PARAMS)

    assert response.status_code == 200
    data: dict[str, Any] = response.json()["data"]
    meta = data["meta"]
    assert (meta["body_record_count"], meta["last_body_record_date"], meta["days_after_last_body"]) == (
        2,
        "2026-06-04",
        3,
    )
    # 只統計本人有效紀錄：另一位 User 的 50 份（5000 kcal）與已軟刪除的 3 份都不得進入
    assert (meta["diet_recorded_days"], meta["diet_imputed_days"], meta["avg_consumed_kcal"]) == (2, 5, 1500.0)
    daily = {point["target_date"]: point for point in data["daily"]}
    assert [(daily[d]["consumed_kcal"], daily[d]["consumed_source"]) for d in _DATES] == [
        (1000.0, "recorded"),
        (1500.0, "imputed"),
        (2000.0, "recorded"),
        (1500.0, "imputed"),
        (1500.0, "imputed"),
        (1500.0, "imputed"),
        (1500.0, "imputed"),
    ]
    # LOCF：06-01～06-03 沿用 06-01 的目標，06-04 起改用 06-04 的快照，06-05 起為末次量測之後的延伸期
    assert [(daily[d]["target_body_record_date"], daily[d]["is_after_last_body"]) for d in _DATES] == [
        ("2026-06-01", False),
        ("2026-06-01", False),
        ("2026-06-01", False),
        ("2026-06-04", False),
        ("2026-06-04", True),
        ("2026-06-04", True),
        ("2026-06-04", True),
    ]
    assert (
        daily["2026-06-01"]["target_kcal"] == daily["2026-06-03"]["target_kcal"] != daily["2026-06-04"]["target_kcal"]
    )
    assert data["energy"]["recorded"]["days_included"] == 2
    assert data["energy"]["recorded"]["total_consumed_kcal"] == 3000.0
    assert data["energy"]["adjusted"]["days_included"] == 7
    assert data["weight"]["last_measured_weight_kg"] == 69.0


async def test_get_energy_balance_insights_given_extension_without_diet_logs_will_not_project_weight(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-072：有兩筆體態、延伸區完全沒有飲食紀錄時，weight 投影為 null，不把「未知攝取」呈現成體重維持不變。"""
    credentials = await api_user_factory.create(module_codes=_POPULATED_MODULES)
    headers = auth_headers(await async_login(async_client, credentials))
    await _seed_insights_user(async_client, headers, servings_by_day={})
    await async_client.patch("/v1/users/me", headers=headers, json={"target_weight_kg": 65})

    response = await async_client.get(_BASE, headers=headers, params=_PARAMS)

    data: dict[str, Any] = response.json()["data"]
    assert data["verdict"]["code"] == "INSUFFICIENT_ENERGY"
    assert data["weight"]["measured_change_kg"] == -1.0
    assert data["weight"]["projected_weight_kg"] is None
    assert data["weight"]["projected_change_kg"] is None
    assert data["goal_progress"] is None
    assert all(point["projected_weight_kg"] is None for point in data["daily"] if point["is_after_last_body"])
