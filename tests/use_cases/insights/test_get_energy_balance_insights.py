"""GetEnergyBalanceInsightsUseCase 單元測試（純函式 + execute 編排）。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from app.features.health.models import BodyMetricLog
from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietDailySummaryRow, DietLogRepository
from app.features.user.repositories import UserRepository
from app.shared.constants import KCAL_PER_KG_FAT, BodyGoalType
from app.use_cases.insights.get_energy_balance_insights import (
    GetEnergyBalanceInsightsUseCase,
    _apply_can_compute_energy,
    _build_daily_points,
    _build_goal_progress,
    _build_goal_projection_extension,
    _build_locf_series,
    _build_meta,
    _build_tdee_calibration,
    _calibration_confidence,
    _ConsumedMaps,
    _display_eta_weeks,
    _effective_rate_toward_goal_kg_per_week,
    _EffectiveWindow,
    _eta_date,
    _eta_duration_weeks,
    _goal_projection_end_date,
    _iter_calendar_days,
    _resolve_effective_window,
    _sum_balance_after_last_body,
    _summarize_energy,
    _summarize_energy_track,
    _summarize_measured_span,
    _summarize_reference,
    _summarize_weight,
    _TargetSnapshot,
    _verdict_for_goal,
)
from app.use_cases.insights.schemas import (
    ConsumedSource,
    EnergyBalanceInsightsParams,
    InsightsCalibrationConfidence,
    InsightsDailyPoint,
    InsightsGoalStatus,
    InsightsVerdictCode,
    InsightsVerdictStatus,
    InsightsWeightSummary,
)


def _d(value: float | int | str) -> Decimal:
    """測試用 Decimal 常數（對齊 repo 回傳型別）。"""
    return Decimal(str(value))


def _approx(actual: Decimal | float | None, expected: Decimal | float, **kwargs: object) -> None:
    """Decimal 欄位與期望值比較；actual 為 None 時直接讓 assert 失敗。"""
    assert actual is not None
    assert float(actual) == pytest.approx(float(expected), **kwargs)  # type: ignore[arg-type]


def _minimal_window(*, effective_end: date) -> _EffectiveWindow:
    return _EffectiveWindow(
        query_start=date(2026, 3, 1),
        query_end=effective_end,
        effective_start=date(2026, 3, 1),
        effective_end=effective_end,
        effective_calendar_days=(effective_end - date(2026, 3, 1)).days + 1,
        body_logs_in_query=[],
        first_body_date=date(2026, 3, 1),
        last_body_date=effective_end,
        days_after_last_body=0,
        can_compare_weight=True,
        can_compute_energy=True,
    )


def _body_log(
    *,
    record_date: date,
    weight: float,
    tdee: float | None = None,
    target: float | None = None,
    bmr: float | None = None,
) -> BodyMetricLog:
    return cast(
        BodyMetricLog,
        SimpleNamespace(
            record_date=record_date,
            weight=weight,
            tdee=tdee,
            target_calories=target if target is not None else tdee,
            bmr=bmr,
        ),
    )


def _diet_row(
    *,
    target_date: date,
    total_calories: Decimal | float,
    total_protein: Decimal | float = 0,
    total_fat: Decimal | float = 0,
    total_carbohydrates: Decimal | float = 0,
    total_sodium: Decimal | float = 0,
    record_count: int = 1,
) -> DietDailySummaryRow:
    return DietDailySummaryRow(
        target_date=target_date,
        total_calories=_d(total_calories) if not isinstance(total_calories, Decimal) else total_calories,
        total_protein=_d(total_protein) if not isinstance(total_protein, Decimal) else total_protein,
        total_fat=_d(total_fat) if not isinstance(total_fat, Decimal) else total_fat,
        total_carbohydrates=_d(total_carbohydrates)
        if not isinstance(total_carbohydrates, Decimal)
        else total_carbohydrates,
        total_sodium=_d(total_sodium) if not isinstance(total_sodium, Decimal) else total_sodium,
        record_count=record_count,
    )


@pytest.mark.unit
def test_iter_calendar_days_given_date_max_will_return_single_day_without_overflow() -> None:
    assert _iter_calendar_days(date.max, date.max) == [date.max]


def test_eta_date_given_result_beyond_date_max_will_return_none() -> None:
    assert _eta_date(date.max, Decimal("1")) is None


def test_goal_projection_end_date_given_effective_end_near_date_max_will_return_none() -> None:
    assert _goal_projection_end_date(date.max, None, None) is None


def test_locf_given_two_snapshots_will_use_first_until_second() -> None:
    """LOCF：3/1～3/25 用第一筆，3/26 起用第二筆。"""
    logs = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0, bmr=1500.0),
        _body_log(record_date=date(2026, 3, 26), weight=69.0, tdee=1900.0, bmr=1450.0),
    ]
    days = [date(2026, 3, 15), date(2026, 3, 26)]
    locf = _build_locf_series(logs, days)

    assert locf[date(2026, 3, 15)].target_kcal == _d(2000)
    assert locf[date(2026, 3, 15)].formula_tdee_kcal == _d(2000)
    assert locf[date(2026, 3, 15)].bmr_kcal == _d(1500)
    assert locf[date(2026, 3, 15)].target_body_record_date == date(2026, 3, 1)
    assert locf[date(2026, 3, 26)].target_kcal == _d(1900)
    assert locf[date(2026, 3, 26)].formula_tdee_kcal == _d(1900)


@pytest.mark.unit
def test_daily_points_given_decimal_consumed_and_locf_will_compute_balance() -> None:
    """Regression：Decimal 攝取與 LOCF 目標相減不應 TypeError。"""
    body = [_body_log(record_date=date(2026, 6, 24), weight=70.0, tdee=2071.65)]
    window = _resolve_effective_window(date(2026, 6, 24), date(2026, 6, 24), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = {
        date(2026, 6, 24): _TargetSnapshot(_d("2071.7"), _d("2071.65"), date(2026, 6, 24)),
    }
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={date(2026, 6, 24): _d("1924.4")},
        avg_consumed_kcal=None,
        diet_recorded_days=1,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)

    assert sum(1 for p in daily if p.consumed_source == ConsumedSource.IMPUTED) == 0
    assert len(daily) == 1
    assert daily[0].balance_kcal == _d("-147.3")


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
        date(2026, 3, 1): _TargetSnapshot(_d(2000), _d(2000), date(2026, 3, 1)),
        date(2026, 3, 2): _TargetSnapshot(_d(2000), _d(2000), date(2026, 3, 1)),
        date(2026, 3, 3): _TargetSnapshot(_d(2000), _d(2000), date(2026, 3, 1)),
    }
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={date(2026, 3, 1): _d(1800), date(2026, 3, 3): _d(2200)},
        avg_consumed_kcal=_d(2000),
        diet_recorded_days=2,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)

    assert sum(1 for p in daily if p.consumed_source == ConsumedSource.IMPUTED) == 1
    day2 = next(p for p in daily if p.target_date == date(2026, 3, 2))
    assert day2.consumed_source == ConsumedSource.IMPUTED
    assert day2.consumed_kcal == _d(2000)
    assert day2.balance_kcal == _d(0)


@pytest.mark.unit
def test_goal_projection_extension_given_cut_rate_will_extend_toward_target() -> None:
    """減脂：延伸點應朝目標體重遞減且終點不低於 target。"""
    window = _minimal_window(effective_end=date(2026, 3, 10))
    extension = _build_goal_projection_extension(
        goal_type=BodyGoalType.CUT,
        target_weight_kg=72.0,
        goal_status=InsightsGoalStatus.IN_PROGRESS,
        rate_energy_kg_per_week=-0.5,
        projected_weight_kg=73.0,
        window=window,
        eta_date_from_weight=date(2026, 4, 1),
        eta_date_from_energy=date(2026, 4, 15),
    )
    assert len(extension) > 0
    assert extension[0].target_date == date(2026, 3, 11)
    assert extension[-1].projected_weight_kg >= 72.0
    assert extension[-1].projected_weight_kg <= extension[0].projected_weight_kg


@pytest.mark.unit
def test_goal_projection_extension_given_reached_will_return_empty() -> None:
    """已達標不延伸。"""
    window = _minimal_window(effective_end=date(2026, 3, 10))
    extension = _build_goal_projection_extension(
        goal_type=BodyGoalType.CUT,
        target_weight_kg=72.0,
        goal_status=InsightsGoalStatus.REACHED,
        rate_energy_kg_per_week=-0.5,
        projected_weight_kg=71.5,
        window=window,
        eta_date_from_weight=None,
        eta_date_from_energy=None,
    )
    assert extension == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("goal_type", "projected", "target", "rate", "expected"),
    [
        (BodyGoalType.CUT, 75.0, 70.0, -0.5, Decimal("0.5")),
        (BodyGoalType.CUT, 75.0, 70.0, 0.3, None),
        (BodyGoalType.BULK, 65.0, 70.0, 0.4, Decimal("0.4")),
        (BodyGoalType.BULK, 65.0, 70.0, -0.2, None),
        (BodyGoalType.MAINTAIN, 72.0, 70.0, -0.3, Decimal("0.3")),
        (BodyGoalType.MAINTAIN, 68.0, 70.0, 0.25, Decimal("0.25")),
        (BodyGoalType.MAINTAIN, 70.0, 70.0, 0.25, None),
        (BodyGoalType.MAINTAIN, 70.0, 70.0, -0.25, None),
    ],
)
def test_effective_rate_toward_goal_given_direction_will_match_goal_type(
    goal_type: BodyGoalType,
    projected: float,
    target: float,
    rate: float,
    expected: Decimal | None,
) -> None:
    """週變化率朝向目標時回傳正值；方向錯誤或 MAINTAIN 已於目標則 None。"""
    result = _effective_rate_toward_goal_kg_per_week(
        goal_type,
        projected_weight_kg=projected,
        target_weight_kg=target,
        rate_kg_per_week=rate,
    )
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)


@pytest.mark.unit
def test_goal_projection_extension_given_maintain_will_stop_at_target() -> None:
    """維持：線性延伸碰到目標體重後停止，不跑滿 180 日。"""
    window = _minimal_window(effective_end=date(2026, 3, 10))
    extension = _build_goal_projection_extension(
        goal_type=BodyGoalType.MAINTAIN,
        target_weight_kg=70.0,
        goal_status=InsightsGoalStatus.IN_PROGRESS,
        rate_energy_kg_per_week=-0.5,
        projected_weight_kg=71.0,
        window=window,
        eta_date_from_weight=date(2026, 5, 1),
        eta_date_from_energy=date(2026, 5, 1),
    )
    assert len(extension) > 0
    assert extension[-1].projected_weight_kg == _d(70)
    assert all(p.projected_weight_kg >= _d(70) for p in extension)


@pytest.mark.unit
def test_summarize_weight_given_extension_without_any_intake_will_not_project_and_skip_goal_progress() -> None:
    """延伸區完全沒有可用攝取（無實記也無法補值）時，不輸出數值投影，也不衍生 goal progress。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=75.0, tdee=2500.0, target=2100.0),
        _body_log(record_date=date(2026, 3, 20), weight=74.0, tdee=2480.0, target=2080.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 25), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={},
        avg_consumed_kcal=None,
        diet_recorded_days=0,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)

    weight = _summarize_weight(window, daily, body)

    assert weight is not None
    assert weight.measured_change_kg == _d(-1)
    assert weight.projected_weight_kg is None
    assert weight.projected_change_kg is None
    assert all(p.projected_weight_kg is None for p in daily if p.is_after_last_body)
    progress = _build_goal_progress(
        goal_type=BodyGoalType.CUT,
        target_weight_kg=72.0,
        weight=weight,
        window=window,
    )
    assert progress is None


@pytest.mark.unit
def test_build_goal_progress_given_two_body_logs_will_include_projection_extension() -> None:
    """goal_progress 含延伸點；execute 路徑整合。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=75.0, tdee=2500.0, target=2100.0),
        _body_log(record_date=date(2026, 3, 20), weight=74.0, tdee=2480.0, target=2080.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 25), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(2000) for day in effective_days},
        avg_consumed_kcal=_d(2000),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None

    progress = _build_goal_progress(
        goal_type=BodyGoalType.CUT,
        target_weight_kg=72.0,
        weight=weight,
        window=window,
    )
    assert progress is not None
    assert progress.goal_status == InsightsGoalStatus.IN_PROGRESS
    if progress.rate_from_energy_kg_per_week is not None and progress.rate_from_energy_kg_per_week < 0:
        assert len(progress.projection_extension) > 0
        assert progress.projection_extension[-1].projected_weight_kg >= 72.0


@pytest.mark.unit
def test_daily_points_given_deficit_vs_maintenance_will_project_weight_loss() -> None:
    """攝取低於維持熱量：無延伸區時推估變化等同實測；delta 反映實測 vs 熱量理論差距。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2200.0, target=1800.0),
        _body_log(record_date=date(2026, 3, 3), weight=69.9, tdee=2200.0, target=1800.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 3), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={
            date(2026, 3, 1): _d(1800),
            date(2026, 3, 2): _d(1800),
            date(2026, 3, 3): _d(1800),
        },
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=3,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None

    energy = _summarize_energy(daily)
    assert energy.adjusted is not None
    reference = _summarize_reference(energy, weight)
    assert reference.adjusted is not None

    # 每日 1800 - 2200 = -400，三日累積 -1200 kcal
    _approx(energy.adjusted.total_balance_vs_maintenance_kcal, -1200.0)
    _approx(reference.adjusted.estimated_change_kg, -1200.0 / KCAL_PER_KG_FAT, abs=0.01)
    _approx(weight.projected_weight_kg, weight.last_measured_weight_kg, abs=0.01)
    _approx(weight.projected_change_kg, weight.measured_change_kg, abs=0.01)
    assert weight.projected_change_kg < 0
    assert reference.adjusted.delta_kg is not None
    _approx(
        reference.adjusted.delta_kg,
        float(weight.projected_change_kg) - float(reference.adjusted.estimated_change_kg),
        abs=0.01,
    )
    # 圖表最後一日仍為能量理論軌，與摘要錨定推估可不同
    assert daily[-1].projected_weight_kg is not None
    assert float(daily[-1].projected_weight_kg) != float(weight.projected_weight_kg)


@pytest.mark.unit
def test_daily_points_given_surplus_vs_maintenance_will_project_weight_gain() -> None:
    """攝取高於維持熱量：無延伸區時推估變化等同實測。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2200.0, target=2400.0),
        _body_log(record_date=date(2026, 3, 2), weight=70.1, tdee=2200.0, target=2400.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 2), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={date(2026, 3, 1): _d(2400), date(2026, 3, 2): _d(2400)},
        avg_consumed_kcal=_d(2400),
        diet_recorded_days=2,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None
    _approx(weight.projected_change_kg, weight.measured_change_kg, abs=0.01)
    assert weight.projected_change_kg > 0


@pytest.mark.unit
def test_summarize_weight_given_days_after_last_body_will_anchor_projection() -> None:
    """最後實測後有延伸區：摘要推估從 last_measured 累積延伸熱量差，而非全區間能量模型。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=81.2, tdee=2200.0, target=1800.0),
        _body_log(record_date=date(2026, 3, 20), weight=76.0, tdee=2200.0, target=1800.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 22), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(1800) for day in effective_days},
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None
    assert window.days_after_last_body == 2

    extension_balance = _sum_balance_after_last_body(daily, weight.last_body_date)
    _approx(extension_balance, -800.0)
    expected_projected = 76.0 + (-800.0 / KCAL_PER_KG_FAT)
    _approx(weight.projected_weight_kg, expected_projected, abs=0.01)
    assert float(weight.projected_weight_kg) < 76.0

    energy = _summarize_energy(daily)
    assert energy.adjusted is not None
    reference = _summarize_reference(energy, weight)
    assert reference.adjusted is not None
    assert reference.adjusted.delta_kg is not None
    assert abs(float(reference.adjusted.delta_kg)) > 0.01

    extension_days = [p for p in daily if p.is_after_last_body]
    assert len(extension_days) == 2
    assert all(p.projected_weight_kg is not None for p in extension_days)
    _approx(extension_days[-1].projected_weight_kg, weight.projected_weight_kg, abs=0.01)


@pytest.mark.unit
def test_daily_points_given_body_with_bmr_will_expose_bmr_kcal() -> None:
    """逐日資料帶出 LOCF BMR。"""
    body = [_body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0, bmr=1500.0)]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 1), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={date(2026, 3, 1): _d(1800)},
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=1,
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)

    _approx(daily[0].bmr_kcal, 1500.0)
    _approx(daily[0].formula_tdee_kcal, 2000.0)


@pytest.mark.unit
def test_calibration_confidence_given_thresholds_will_classify() -> None:
    """confidence：14 天且 80% 覆蓋率為 high。"""
    assert _calibration_confidence(14, 17) == InsightsCalibrationConfidence.HIGH
    assert _calibration_confidence(7, 10) == InsightsCalibrationConfidence.MEDIUM
    assert _calibration_confidence(3, 10) == InsightsCalibrationConfidence.LOW


@pytest.mark.unit
def test_build_tdee_calibration_given_weight_loss_will_compute_delta() -> None:
    """TDEE 校正：體重下降時 actual 應高於公式 TDEE（2000）。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0, target=1800.0),
        _body_log(record_date=date(2026, 3, 15), weight=69.5, tdee=2000.0, target=1800.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 15), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(1800) for day in effective_days},
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None

    calibration = _build_tdee_calibration(
        window=window,
        weight=weight,
        daily=daily,
        locf=locf,
    )
    assert calibration is not None
    # 早晨量測：半開區間天數 = measured_span_days（不含 last_body 日）
    span_days = weight.measured_span_days
    # 比較基準是不含 offset 的公式 TDEE（2000），不是目標日均（1800）
    _approx(calibration.formula_tdee_per_day, 2000.0, abs=0.01)
    expected_actual = (1800.0 * span_days - float(weight.measured_change_kg) * KCAL_PER_KG_FAT) / span_days
    _approx(calibration.actual_tdee_per_day, round(expected_actual, 2), abs=0.01)
    assert calibration.tdee_delta_per_day is not None
    assert calibration.actual_tdee_per_day is not None
    assert calibration.calibrated_target_kcal is not None
    _approx(
        calibration.calibrated_target_kcal,
        float(calibration.actual_tdee_per_day) + 1800.0 - 2000.0,
        abs=0.01,
    )


@pytest.mark.unit
def test_build_tdee_calibration_given_accurate_formula_and_calorie_offset_will_not_flag_higher_than_formula() -> None:
    """減脂 offset −500 且實際代謝等於公式時，delta 應為 0，不可因 offset 被誤判為「高於公式」。

    攝取 = 目標（2000），體重變化恰為 offset 預期的赤字，等於實際消耗 = 公式 TDEE（2500）。
    """
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2500.0, target=2000.0),
        _body_log(record_date=date(2026, 3, 15), weight=70.0, tdee=2500.0, target=2000.0),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 15), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(2500) for day in effective_days},
        avg_consumed_kcal=_d(2500),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None

    calibration = _build_tdee_calibration(window=window, weight=weight, daily=daily, locf=locf)

    assert calibration is not None
    # 吃 2500、體重不變 → 實際消耗 2500 = 公式 TDEE，兩者應一致
    _approx(calibration.formula_tdee_per_day, 2500.0, abs=0.01)
    _approx(calibration.actual_tdee_per_day, 2500.0, abs=0.01)
    _approx(calibration.tdee_delta_per_day, 0.0, abs=0.01)
    assert calibration.calibration_note_code != "TDEE_HIGHER_THAN_FORMULA"


@pytest.mark.unit
def test_build_tdee_calibration_given_missing_metabolic_snapshot_will_return_none() -> None:
    """TDEE 校正：兩筆體態皆缺 target_calories 與 tdee 時，即使有 recorded 飲食也不可產生看似有效的校正結果。"""
    body = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=None, target=None),
        _body_log(record_date=date(2026, 3, 15), weight=69.5, tdee=None, target=None),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 15), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    assert window.can_compute_energy is False
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(1800) for day in effective_days},
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None

    calibration = _build_tdee_calibration(
        window=window,
        weight=weight,
        daily=daily,
        locf=locf,
    )
    assert calibration is None


@pytest.mark.unit
def test_summarize_measured_span_given_imputed_will_include_in_consumed_total() -> None:
    """半開區間內 imputed 計入加總；last_body 日排除；recorded_days 只數實記日。"""
    weight = InsightsWeightSummary(
        first_body_date=date(2026, 3, 1),
        last_body_date=date(2026, 3, 3),
        start_weight_kg=_d(70),
        last_measured_weight_kg=_d("69.8"),
        measured_change_kg=_d("-0.2"),
        projected_weight_kg=_d("69.8"),
        projected_change_kg=_d("-0.2"),
        measured_span_days=2,
        full_span_days=2,
    )
    daily = [
        InsightsDailyPoint(
            target_date=date(2026, 3, 1),
            consumed_kcal=_d("1800.01"),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=_d("2000.01"),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(-200),
            weight_kg=_d(70),
            projected_weight_kg=_d("69.97"),
            formula_tdee_kcal=_d(2000),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 2),
            consumed_kcal=_d("2200.02"),
            consumed_source=ConsumedSource.IMPUTED,
            target_kcal=_d("2000.02"),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(200),
            weight_kg=None,
            projected_weight_kg=_d("69.95"),
            formula_tdee_kcal=_d(2000),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 3),
            consumed_kcal=_d(2500),
            consumed_source=ConsumedSource.IMPUTED,
            target_kcal=_d(2000),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(500),
            weight_kg=_d("69.8"),
            projected_weight_kg=_d("69.8"),
            formula_tdee_kcal=_d(2000),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
    ]
    totals = _summarize_measured_span(daily, weight)
    assert totals is not None
    # [3/1, 3/3)；末日 2500 不計入，且校正中介值全程保留 Decimal。
    assert totals.total_consumed_kcal == Decimal("4000.03")
    assert totals.total_target_kcal == Decimal("4000.03")
    assert totals.offset_per_day == Decimal("0.02")
    assert totals.recorded_days == 1


@pytest.mark.unit
def test_summarize_measured_span_given_missing_target_day_will_return_none() -> None:
    """半開區間內任一曆日缺 target_kcal（LOCF 缺 target_calories 與 tdee）時應回 None，不可把缺值當 0 加總。"""
    weight = InsightsWeightSummary(
        first_body_date=date(2026, 3, 1),
        last_body_date=date(2026, 3, 3),
        start_weight_kg=_d(70),
        last_measured_weight_kg=_d("69.8"),
        measured_change_kg=_d("-0.2"),
        projected_weight_kg=_d("69.8"),
        projected_change_kg=_d("-0.2"),
        measured_span_days=2,
        full_span_days=2,
    )
    daily = [
        InsightsDailyPoint(
            target_date=date(2026, 3, 1),
            consumed_kcal=_d(1800),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=None,
            target_body_record_date=None,
            is_after_last_body=False,
            balance_kcal=None,
            weight_kg=_d(70),
            projected_weight_kg=_d("69.9"),
            formula_tdee_kcal=None,
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 2),
            consumed_kcal=_d(2000),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=None,
            target_body_record_date=None,
            is_after_last_body=False,
            balance_kcal=None,
            weight_kg=None,
            projected_weight_kg=_d("69.8"),
            formula_tdee_kcal=None,
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
    ]
    assert _summarize_measured_span(daily, weight) is None


@pytest.mark.unit
def test_build_tdee_calibration_given_bmr_snapshot_will_expose_locf_bmr() -> None:
    """last_body 日 LOCF BMR 暴露於 locf_bmr_kcal。"""
    body = [
        _body_log(
            record_date=date(2026, 3, 1),
            weight=70.0,
            tdee=2000.0,
            target=1800.0,
            bmr=1650.0,
        ),
        _body_log(
            record_date=date(2026, 3, 8),
            weight=69.5,
            tdee=2000.0,
            target=1800.0,
            bmr=1680.0,
        ),
    ]
    window = _resolve_effective_window(date(2026, 3, 1), date(2026, 3, 8), body)
    effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
    locf = _build_locf_series(body, effective_days)
    window = _apply_can_compute_energy(window, effective_days, locf)
    consumed_maps = _ConsumedMaps(
        consumed_by_date={day: _d(1800) for day in effective_days},
        avg_consumed_kcal=_d(1800),
        diet_recorded_days=len(effective_days),
        diet_imputed_days=0,
    )
    daily = _build_daily_points(window, locf, consumed_maps, body)
    weight = _summarize_weight(window, daily, body)
    assert weight is not None
    assert weight.projected_weight_kg is not None
    assert weight.projected_change_kg is not None

    calibration = _build_tdee_calibration(
        window=window,
        weight=weight,
        daily=daily,
        locf=locf,
    )
    assert calibration is not None
    _approx(calibration.locf_bmr_kcal, 1680.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("goal_type", "remaining", "rate", "projected", "target", "expected"),
    [
        (BodyGoalType.CUT, 0.5, -0.048, 72.5, 72.0, 10.42),
        (BodyGoalType.CUT, 0.5, 0.1, 72.5, 72.0, None),
        (BodyGoalType.BULK, 2.0, 0.5, 68.0, 70.0, 4.0),
        (BodyGoalType.BULK, 2.0, -0.2, 68.0, 70.0, None),
        (BodyGoalType.MAINTAIN, 0.3, -0.05, 72.3, 72.0, 6.0),
        (BodyGoalType.MAINTAIN, 0.3, 0.05, 71.7, 72.0, 6.0),
        (BodyGoalType.MAINTAIN, 0.3, 0.05, 72.3, 72.0, None),
    ],
)
def test_eta_weeks_given_goal_and_rate_will_respect_direction(
    goal_type: BodyGoalType,
    remaining: float,
    rate: float,
    projected: float,
    target: float,
    expected: float | None,
) -> None:
    """ETA：減脂負 rate、增肌正 rate 才有值；方向錯誤為 null。"""
    result = _display_eta_weeks(
        _eta_duration_weeks(
            goal_type,
            remaining,
            rate,
            InsightsGoalStatus.IN_PROGRESS,
            projected,
            target,
        )
    )
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected, abs=0.01)


@pytest.mark.unit
def test_eta_weeks_given_reached_or_zero_rate_will_return_none() -> None:
    """已達標或速率為 0 時 ETA 為 null。"""
    assert (
        _eta_duration_weeks(
            BodyGoalType.CUT,
            0.5,
            -0.05,
            InsightsGoalStatus.REACHED,
            72.5,
            72.0,
        )
        is None
    )
    assert (
        _eta_duration_weeks(
            BodyGoalType.CUT,
            0.5,
            0.0,
            InsightsGoalStatus.IN_PROGRESS,
            72.5,
            72.0,
        )
        is None
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("effective_end", "duration_weeks", "expected"),
    [
        (date(2026, 3, 10), Decimal("0.11"), date(2026, 3, 11)),
        (date(2026, 3, 10), Decimal(1) / Decimal(7), date(2026, 3, 11)),
        (date(2026, 3, 10), Decimal("0.1428572"), date(2026, 3, 12)),
        (date(2026, 3, 30), Decimal("0.3"), date(2026, 4, 2)),
        (date(2026, 3, 30), None, None),
    ],
)
def test_eta_date_given_exact_duration_will_use_first_reachable_calendar_day(
    effective_end: date,
    duration_weeks: Decimal | None,
    expected: date | None,
) -> None:
    """ETA曆日不受兩位週數顯示rounding影響，且不早於數學可達日。"""
    assert _eta_date(effective_end, duration_weeks) == expected


@pytest.mark.unit
def test_goal_progress_given_subday_eta_will_extend_to_target_next_day() -> None:
    """未達標且ETA小於一日時，extension仍應於翌日到target。"""
    effective_end = date(2026, 3, 31)
    weight = InsightsWeightSummary(
        first_body_date=date(2026, 3, 24),
        last_body_date=date(2026, 3, 24),
        start_weight_kg=_d("70.11"),
        last_measured_weight_kg=_d("70.11"),
        measured_change_kg=_d(0),
        projected_weight_kg=_d("70.01"),
        projected_change_kg=_d("-0.10"),
        measured_span_days=0,
        full_span_days=7,
    )

    progress = _build_goal_progress(
        goal_type=BodyGoalType.CUT,
        target_weight_kg=_d(70),
        weight=weight,
        window=_minimal_window(effective_end=effective_end),
    )
    assert progress is not None

    assert progress.eta_weeks_from_energy == pytest.approx(0.1)
    assert progress.eta_date_from_energy == date(2026, 4, 1)
    assert len(progress.projection_extension) == 1
    assert progress.projection_extension[-1].projected_weight_kg == _d(70)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("goal_type", "avg_balance", "expected_status", "expected_code"),
    [
        (BodyGoalType.CUT, -100, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.CUT_DEFICIT_OK),
        (BodyGoalType.CUT, 0, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.CUT_DEFICIT_OK),
        (BodyGoalType.CUT, 50, InsightsVerdictStatus.MIXED, InsightsVerdictCode.CUT_NEAR_MAINTENANCE),
        (BodyGoalType.CUT, 100, InsightsVerdictStatus.OFF_TRACK, InsightsVerdictCode.CUT_SURPLUS),
        (BodyGoalType.BULK, 100, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.BULK_SURPLUS_OK),
        (BodyGoalType.BULK, 0, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.BULK_SURPLUS_OK),
        (BodyGoalType.BULK, -50, InsightsVerdictStatus.MIXED, InsightsVerdictCode.BULK_NEAR_MAINTENANCE),
        (BodyGoalType.BULK, -100, InsightsVerdictStatus.OFF_TRACK, InsightsVerdictCode.BULK_DEFICIT),
        (BodyGoalType.MAINTAIN, -100, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.MAINTAIN_BALANCED),
        (BodyGoalType.MAINTAIN, -50, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.MAINTAIN_BALANCED),
        (BodyGoalType.MAINTAIN, 0, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.MAINTAIN_BALANCED),
        (BodyGoalType.MAINTAIN, 50, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.MAINTAIN_BALANCED),
        (BodyGoalType.MAINTAIN, 100, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.MAINTAIN_BALANCED),
        (BodyGoalType.MAINTAIN, -101, InsightsVerdictStatus.MIXED, InsightsVerdictCode.MAINTAIN_DRIFT),
        (BodyGoalType.MAINTAIN, 101, InsightsVerdictStatus.MIXED, InsightsVerdictCode.MAINTAIN_DRIFT),
    ],
)
def test_verdict_given_plan_balance_boundary_will_follow_plan_contract(
    goal_type: BodyGoalType,
    avg_balance: int,
    expected_status: InsightsVerdictStatus,
    expected_code: InsightsVerdictCode,
) -> None:
    """verdict以飲食計畫target為準，精準命中不得被重複套用goal direction。"""
    verdict = _verdict_for_goal(goal_type, Decimal(avg_balance))

    assert verdict.status == expected_status
    assert verdict.code == expected_code


@pytest.mark.unit
def test_energy_track_recorded_given_imputed_days_will_exclude_them() -> None:
    """recorded 軌僅加總實際飲食日。"""
    daily = [
        InsightsDailyPoint(
            target_date=date(2026, 3, 1),
            consumed_kcal=_d(1800),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=_d(2000),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(-200),
            weight_kg=_d(70),
            projected_weight_kg=_d("69.97"),
            formula_tdee_kcal=_d(2000),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 2),
            consumed_kcal=_d(2000),
            consumed_source=ConsumedSource.IMPUTED,
            target_kcal=_d(2000),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(0),
            weight_kg=None,
            projected_weight_kg=_d("69.97"),
            formula_tdee_kcal=_d(2000),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
    ]
    recorded = _summarize_energy_track(daily, include_imputed=False)
    adjusted = _summarize_energy_track(daily, include_imputed=True)

    assert recorded is not None
    assert recorded.days_included == 1
    assert adjusted is not None
    assert adjusted.days_included == 2


@pytest.mark.unit
def test_energy_track_given_plan_offset_will_expose_maintenance_totals() -> None:
    """減脂計畫：累積目標低於維持熱量；維持熱量差與手算一致。"""
    daily = [
        InsightsDailyPoint(
            target_date=date(2026, 3, 1),
            consumed_kcal=_d(2000),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=_d(1800),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(200),
            weight_kg=_d(70),
            projected_weight_kg=_d("69.97"),
            formula_tdee_kcal=_d(2200),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
        InsightsDailyPoint(
            target_date=date(2026, 3, 2),
            consumed_kcal=_d(2000),
            consumed_source=ConsumedSource.RECORDED,
            target_kcal=_d(1800),
            target_body_record_date=date(2026, 3, 1),
            is_after_last_body=False,
            balance_kcal=_d(200),
            weight_kg=None,
            projected_weight_kg=_d("69.95"),
            formula_tdee_kcal=_d(2200),
            bmr_kcal=None,
            calibrated_target_kcal=None,
        ),
    ]
    track = _summarize_energy_track(daily, include_imputed=False)
    assert track is not None
    _approx(track.total_target_kcal, 3600.0)
    _approx(track.total_maintenance_kcal, 4400.0)
    assert track.total_target_kcal < track.total_maintenance_kcal
    _approx(track.total_balance_kcal, 400.0)
    _approx(track.total_balance_vs_maintenance_kcal, -400.0)
    _approx(track.avg_balance_vs_maintenance_per_day, -200.0)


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

    assert result.verdict.code == InsightsVerdictCode.INSUFFICIENT_BODY_METRIC
    assert result.energy is None
    assert result.meta.can_compute_energy is False
    assert result.tdee_calibration is None
    assert len(result.daily) == 31
    assert all(p.consumed_source is None for p in result.daily)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_two_body_logs_will_return_tdee_calibration() -> None:
    """execute：≥2 筆體態且有飲食時回傳 tdee_calibration。"""
    body_logs = [
        _body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0, target=1800.0),
        _body_log(record_date=date(2026, 3, 10), weight=69.5, tdee=2000.0, target=1800.0),
    ]
    diet_rows = [_diet_row(target_date=date(2026, 3, d), total_calories=1800.0) for d in range(1, 11)]

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(
        return_value=SimpleNamespace(profile=SimpleNamespace(goal_type="cut", target_weight_kg=65.0))
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_daily_summary_rows = AsyncMock(return_value=diet_rows)
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.list_logs_in_range_asc = AsyncMock(return_value=body_logs)
    body_repo.list_logs_up_to_asc = AsyncMock(return_value=body_logs)

    uc = GetEnergyBalanceInsightsUseCase(user_repo, diet_repo, body_repo)
    result = await uc.execute(
        user_id=1,
        params=EnergyBalanceInsightsParams(start_date=date(2026, 3, 1), end_date=date(2026, 3, 10)),
    )

    assert result.tdee_calibration is not None
    assert result.tdee_calibration.actual_tdee_per_day is not None
    if result.tdee_calibration.confidence != InsightsCalibrationConfidence.LOW:
        assert all(p.calibrated_target_kcal is not None for p in result.daily)

    assert result.goal_progress is not None
    assert result.goal_progress.goal_status == InsightsGoalStatus.IN_PROGRESS
    assert result.goal_progress.eta_weeks_from_weight is not None
    assert result.goal_progress.eta_weeks_from_weight > 0
    assert result.goal_progress.eta_date_from_weight is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_single_body_will_skip_tdee_calibration() -> None:
    """execute：僅 1 筆體態時 tdee_calibration 為 null。"""
    body_logs = [_body_log(record_date=date(2026, 3, 1), weight=70.0, tdee=2000.0)]
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_with_profile_by_id = AsyncMock(
        return_value=SimpleNamespace(profile=SimpleNamespace(goal_type="maintain", target_weight_kg=None))
    )
    diet_repo = AsyncMock(spec=DietLogRepository)
    diet_repo.get_daily_summary_rows = AsyncMock(
        return_value=[_diet_row(target_date=date(2026, 3, 1), total_calories=2000.0)]
    )
    body_repo = AsyncMock(spec=BodyMetricLogRepository)
    body_repo.list_logs_in_range_asc = AsyncMock(return_value=body_logs)
    body_repo.list_logs_up_to_asc = AsyncMock(return_value=body_logs)

    uc = GetEnergyBalanceInsightsUseCase(user_repo, diet_repo, body_repo)
    result = await uc.execute(
        user_id=1,
        params=EnergyBalanceInsightsParams(start_date=date(2026, 3, 1), end_date=date(2026, 3, 5)),
    )

    assert result.tdee_calibration is None


@pytest.mark.unit
def test_build_meta_given_half_up_tie_coverage_will_round_half_up() -> None:
    # 21/32 = 0.65625：內建 round（銀行家進位）得 0.6562，ROUND_HALF_UP 得 0.6563，需與前端 roundHalfUp 一致
    window = SimpleNamespace(
        effective_start=date(2026, 1, 1),
        effective_end=date(2026, 2, 1),
        effective_calendar_days=32,
        body_logs_in_query=[],
        last_body_date=None,
        days_after_last_body=0,
        can_compute_energy=False,
        can_compare_weight=False,
    )
    consumed = SimpleNamespace(diet_recorded_days=21, diet_imputed_days=0, avg_consumed_kcal=None)
    params = SimpleNamespace(start_date=date(2026, 1, 1), end_date=date(2026, 2, 1))

    meta = _build_meta(
        cast(EnergyBalanceInsightsParams, params),
        cast(_EffectiveWindow, window),
        cast(_ConsumedMaps, consumed),
        BodyGoalType.MAINTAIN,
    )

    assert meta.diet_coverage_ratio == 0.6563
