from __future__ import annotations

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
