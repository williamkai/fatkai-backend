"""GetEnergyBalanceInsightsUseCase 單元測試（純函式 + execute 編排）。"""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietLogRepository
from app.features.user.repositories import UserRepository
from app.use_cases.insights.get_energy_balance_insights import (
    GetEnergyBalanceInsightsUseCase,
    _apply_can_compute_energy,
    _build_daily_points,
    _build_locf_series,
    _ConsumedMaps,
    _iter_calendar_days,
    _resolve_effective_window,
    _summarize_energy_track,
    _TargetSnapshot,
)
from app.use_cases.insights.schemas import ConsumedSource, EnergyBalanceInsightsParams


def _body_log(*, record_date: date, weight: float, tdee: float, target: float | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        record_date=record_date,
        weight=weight,
        tdee=tdee,
        target_calories=target if target is not None else tdee,
    )


@pytest.mark.unit
def test_locf_given_two_snapshots_will_use_first_until_second() -> None:
    """LOCF：3/1～3/25 用第一筆，3/26 起用第二筆。"""
    logs = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0),
        _body_log(record_date=date(2026, 3, 26), weight=69.0, tdee=1900.0),
    ]
    days = [date(2026, 3, 15), date(2026, 3, 26)]
    locf = _build_locf_series(logs, days)

    assert locf[date(2026, 3, 15)].target_kcal == 2000.0
    assert locf[date(2026, 3, 15)].target_body_record_date == date(2026, 3, 1)
    assert locf[date(2026, 3, 26)].target_kcal == 1900.0


@pytest.mark.unit
def test_resolve_window_given_body_in_range_will_set_effective_start_to_first_body() -> None:
    """有效起日 = max(query_start, 第一筆區間內體態)。"""
    logs = [_body_log(record_date=date(2026, 3, 10), weight=70.0, tdee=2000.0)]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 31), logs)

    assert window.effective_start == date(2026, 3, 10)
    assert window.can_compare_weight is False


@pytest.mark.unit
def test_daily_points_given_missing_diet_will_impute_with_average() -> None:
    """缺飲食日：以有效區間有紀錄日平均補值。"""
    body = [_body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0)]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 3), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = {
        date(2026, 3, 1): _TargetSnapshot(2000.0, date(2026, 3, 1)),
        date(2026, 3, 2): _TargetSnapshot(2000.0, date(2026, 3, 1)),
        date(2026, 3, 3): _TargetSnapshot(2000.0, date(2026, 3, 1)),
    }
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={date(2026, 3, 1): 1800.0, date(2026, 3, 3): 2200.0},
        avg_consumed_kcal=2000.0,
        diet_recorded_days=2,
        diet_imputed_days=0,
    )
    daily, imputed = _build_daily_points(window, locf, consumed_maps, body)

    assert imputed == 1
    day2 = next(p for p in daily if p.target_date == date(2026, 3, 2))
    assert day2.consumed_source == ConsumedSource.IMPUTED
    assert day2.consumed_kcal == 2000.0
    assert day2.balance_kcal == 0.0


@pytest.mark.unit
def test_energy_track_recorded_excludes_imputed_days() -> None:
    """recorded 軌僅加總實際飲食日。"""
    from app.use_cases.insights.schemas import InsightsDailyPoint

    daily = [
        InsightsDailyPoint(
            target_date=date(2026, 3, 1),
            consumed_kcal=1800.0,
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=2000.0,
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=-200.0,
            weight_kg=70.0,
            projected_weight_kg=70.03,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 2),
            consumed_kcal=2000.0,
            consumed_source=ConsumedSource.IMPUTED,
            target_kcal=2000.0,
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=0.0,
            weight_kg=None,
            projected_weight_kg=70.03,
        ),
    ]
    recorded = _summarize_energy_track(daily, include_imputed=False)
    adjusted = _summarize_energy_track(daily, include_imputed=True)

    assert recorded is not None
    assert recorded.days_included == 1
    assert adjusted is not None
    assert adjusted.days_included == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_no_body_will_return_insufficient_verdict() -> None:
    """execute：無體態時 verdict 為 INSUFFICIENT_BODY_METRIC。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(
        return_value=SimpleNamespace(profile=SimpleNamespace(goal_type="cut", target_weight_kg=65.0))
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_daily_summary_rows = AsyncMock(return_value=[])
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.list_logs_in_range_asc = AsyncMock(return_value=[])
    body_repo.list_logs_up_to_asc = AsyncMock(return_value=[])

    uc = GetEnergyBalanceInsightsUseCase(user_repo, diet_repo, body_repo)
    result = await uc.execute(
        user_id=1,
        params=EnergyBalanceInsightsParams(start_date=date(2026, 3, 1), end_date=date(2026, 3, 31)),
    )

    assert result.verdict.code == "INSUFFICIENT_BODY_METRIC"
    assert result.energy is None
    assert result.meta.can_compute_energy is False
