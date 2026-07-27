from __future__ import annotations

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
