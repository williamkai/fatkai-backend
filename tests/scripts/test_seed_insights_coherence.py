"""驗證 seed 劇本與 GetEnergyBalanceInsightsUseCase 輸出一致。"""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietDailySummaryRow, DietLogRepository
from app.features.user.repositories import UserRepository
from app.use_cases.insights.get_energy_balance_insights import GetEnergyBalanceInsightsUseCase
from app.use_cases.insights.schemas import EnergyBalanceInsightsParams
from scripts.seed_dev_data import CUT_SCENARIO, build_day_plan


def _body_from_plan(plan) -> SimpleNamespace:
    return SimpleNamespace(
        record_date=plan.record_date,
        weight=plan.weight_kg,
        tdee=plan.tdee,
        target_calories=plan.target_kcal,
        bmr=plan.bmr,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_insights_given_seed_day_plan_will_compute_energy_with_small_delta() -> None:
    start = date(2026, 1, 1)
    end = date(2026, 3, 31)
    plans = build_day_plan(start, end, CUT_SCENARIO)
    body_logs = [_body_from_plan(p) for p in plans]

    diet_rows = [
        DietDailySummaryRow(
            target_date=p.record_date,
            total_calories=p.planned_consumed_kcal,
            total_protein=0.0,
            total_fat=0.0,
            total_carbohydrates=0.0,
            total_sodium=0.0,
            record_count=1,
        )
        for p in plans
        if (p.record_date.toordinal() * 31) % 100 < 75
    ]

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(
        return_value=SimpleNamespace(
            profile=SimpleNamespace(
                goal_type=CUT_SCENARIO.goal_type,
                target_weight_kg=CUT_SCENARIO.target_weight_kg,
            )
        )
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_daily_summary_rows = AsyncMock(return_value=diet_rows)
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.list_logs_in_range_asc = AsyncMock(return_value=body_logs)
    body_repo.list_logs_up_to_asc = AsyncMock(return_value=body_logs)

    uc = GetEnergyBalanceInsightsUseCase(user_repo, diet_repo, body_repo)
    result = await uc.execute(
        user_id=1,
        params=EnergyBalanceInsightsParams(start_date=start, end_date=end),
    )

    assert result.meta.can_compute_energy is True
    assert result.meta.can_compare_weight is True
    assert result.energy is not None
    assert result.reference is not None
    assert result.reference.adjusted is not None
    assert result.weight is not None

    assert result.weight.measured_change_kg == pytest.approx(-2.5, abs=0.01)
    estimated = result.reference.adjusted.estimated_change_kg
    assert estimated < 0
    assert result.weight.projected_change_kg == pytest.approx(estimated, abs=0.01)
    assert result.reference.adjusted.delta_kg == pytest.approx(0.0, abs=0.01)
