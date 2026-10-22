# tests/services/test_weight_trend.py
"""體重趨勢純計算單元測試（7 日平均、EWMA、回歸速度、分類、停滯、波動、週統計、ETA）。"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.features.health.constants import GoalEtaReason, WeightDayFlag, WeightRateClass
from app.features.health.utils.weight_trend import (
    build_ewma_trend,
    classify_rate,
    estimate_goal_eta,
    flag_deviation,
    is_plateau,
    regression_loss_rate_kg_per_week,
    weekly_stats,
    window_average,
)
from app.shared.constants import BodyGoalType

pytestmark = pytest.mark.unit

D0 = date(2026, 9, 1)  # 週二


def _series(values: list[str], start: date = D0) -> dict[date, Decimal]:
    """連續日曆天體重序列。"""
    return {start + timedelta(days=i): Decimal(v) for i, v in enumerate(values)}


def test_window_average_given_enough_samples_will_return_average() -> None:
    weights = _series(["70", "71", "72", "73"])
    avg, count = window_average(weights, D0 + timedelta(days=3))
    assert (avg, count) == (Decimal("71.5"), 4)


def test_window_average_given_fewer_than_four_samples_will_return_none() -> None:
    weights = _series(["70", "71", "72"])
    avg, count = window_average(weights, D0 + timedelta(days=2))
    assert avg is None
    assert count == 3


def test_window_average_given_old_records_will_exclude_outside_window() -> None:
    weights = {D0: Decimal("90"), **_series(["70", "70", "70", "70"], D0 + timedelta(days=10))}
    avg, count = window_average(weights, D0 + timedelta(days=13))
    assert (avg, count) == (Decimal("70"), 4)


def test_build_ewma_trend_given_gap_will_carry_previous_trend() -> None:
    weights = {D0: Decimal("70"), D0 + timedelta(days=2): Decimal("71")}
    trend = build_ewma_trend(weights, D0, D0 + timedelta(days=3))
    assert trend[D0] == Decimal("70")
    assert trend[D0 + timedelta(days=1)] == Decimal("70")
    assert trend[D0 + timedelta(days=2)] == Decimal("70.1")
    assert trend[D0 + timedelta(days=3)] == Decimal("70.1")


def test_build_ewma_trend_given_no_record_before_start_will_omit_leading_days() -> None:
    weights = {D0 + timedelta(days=2): Decimal("70")}
    trend = build_ewma_trend(weights, D0, D0 + timedelta(days=3))
    assert D0 not in trend
    assert trend[D0 + timedelta(days=2)] == Decimal("70")


def test_flag_deviation_given_over_threshold_will_flag_water_fluctuation() -> None:
    assert flag_deviation(Decimal("1.01")) is WeightDayFlag.LIKELY_WATER_FLUCTUATION
    assert flag_deviation(Decimal("-1.5")) is WeightDayFlag.LIKELY_WATER_FLUCTUATION


def test_flag_deviation_given_within_threshold_will_return_none() -> None:
    assert flag_deviation(Decimal("1.0")) is None
    assert flag_deviation(None) is None


def test_regression_given_linear_loss_will_return_positive_weekly_rate() -> None:
    weights = _series([str(Decimal("80") - Decimal("0.1") * i) for i in range(14)])
    rate = regression_loss_rate_kg_per_week(weights, D0 + timedelta(days=13), 14)
    assert rate is not None
    assert rate.quantize(Decimal("0.01")) == Decimal("0.70")


def test_regression_given_noisy_endpoints_will_not_use_two_point_difference() -> None:
    values = [str(Decimal("80") - Decimal("0.1") * i) for i in range(13)]
    weights = _series([*values, "81"])
    rate = regression_loss_rate_kg_per_week(weights, D0 + timedelta(days=13), 14)
    two_point = (Decimal("80") - Decimal("81")) / 13 * 7
    assert rate is not None
    assert rate != -two_point


def test_regression_given_too_few_points_will_return_none() -> None:
    weights = _series(["80", "79.9", "79.8"])
    assert regression_loss_rate_kg_per_week(weights, D0 + timedelta(days=2), 14) is None


def test_regression_given_gain_will_return_negative_rate() -> None:
    weights = _series(["70", "70.2", "70.4", "70.6", "70.8"])
    rate = regression_loss_rate_kg_per_week(weights, D0 + timedelta(days=4), 14)
    assert rate is not None
    assert rate < 0


@pytest.mark.parametrize(
    ("pct", "expected"),
    [
        ("-0.1", WeightRateClass.GAINING),
        ("0", WeightRateClass.VERY_SLOW),
        ("0.24", WeightRateClass.VERY_SLOW),
        ("0.25", WeightRateClass.SLOW),
        ("0.49", WeightRateClass.SLOW),
        ("0.5", WeightRateClass.MODERATE),
        ("1.0", WeightRateClass.MODERATE),
        ("1.01", WeightRateClass.FAST),
    ],
)
def test_classify_rate_given_boundary_pct_will_return_expected_class(pct: str, expected: WeightRateClass) -> None:
    assert classify_rate(Decimal(pct)) is expected


def test_is_plateau_given_less_than_21_days_will_be_false() -> None:
    weights = _series(["70"] * 15)
    assert is_plateau(weights, D0 + timedelta(days=14)) is False


def test_is_plateau_given_flat_for_three_weeks_will_be_true() -> None:
    weights = _series(["70"] * 28)
    assert is_plateau(weights, D0 + timedelta(days=27)) is True


def test_is_plateau_given_still_losing_will_be_false() -> None:
    weights = _series([str(Decimal("80") - Decimal("0.1") * i) for i in range(28)])
    assert is_plateau(weights, D0 + timedelta(days=27)) is False


def test_is_plateau_given_short_flat_spike_after_loss_will_be_false() -> None:
    """持續減重後最近 10 天水分上升：視窗不足 21 天持平，不判停滯。"""
    losing = [str(Decimal("80") - Decimal("0.1") * i) for i in range(18)]
    weights = _series([*losing, *["78.5"] * 10])
    assert is_plateau(weights, D0 + timedelta(days=27)) is False


def test_weekly_stats_given_two_weeks_will_compute_change_vs_previous_week() -> None:
    mon = date(2026, 9, 7)  # 週一
    weights = {
        **_series(["72", "72", "72", "72"], mon - timedelta(days=7)),
        **_series(["71", "71", "71", "71"], mon),
    }
    stats = weekly_stats(weights, mon, mon + timedelta(days=6))
    assert [s.week_start for s in stats] == [mon]
    assert stats[0].avg == Decimal("71")
    assert (stats[0].min, stats[0].max, stats[0].count) == (Decimal("71"), Decimal("71"), 4)
    assert stats[0].change_kg == Decimal("-1")
    assert stats[0].change_pct is not None
    assert stats[0].change_pct.quantize(Decimal("0.01")) == Decimal("-1.39")
    assert stats[0].low_confidence is False


def test_weekly_stats_given_no_previous_week_will_return_null_change() -> None:
    mon = date(2026, 9, 7)
    stats = weekly_stats(_series(["71"] * 3, mon), mon, mon + timedelta(days=6))
    assert stats[0].change_kg is None
    assert stats[0].change_pct is None
    assert stats[0].low_confidence is True


def test_weekly_stats_given_week_starts_before_from_will_include_that_week() -> None:
    mon = date(2026, 9, 7)
    weights = _series(["71"] * 7, mon)
    stats = weekly_stats(weights, mon + timedelta(days=3), mon + timedelta(days=6))
    assert [s.week_start for s in stats] == [mon]


def test_estimate_goal_eta_given_loss_will_return_date_range() -> None:
    today = date(2026, 10, 1)
    eta = estimate_goal_eta(Decimal("70"), Decimal("65"), Decimal("0.5"), today)
    assert eta.reason is None
    assert eta.remaining_kg == Decimal("5")
    assert eta.eta_earliest == today + timedelta(days=round(5 / 0.6 * 7))
    assert eta.eta_latest == today + timedelta(days=round(5 / 0.4 * 7))


def test_estimate_goal_eta_given_wrong_direction_will_return_reason() -> None:
    eta = estimate_goal_eta(Decimal("70"), Decimal("65"), Decimal("-0.2"), date(2026, 10, 1))
    assert eta.reason is GoalEtaReason.WRONG_DIRECTION
    assert eta.eta_earliest is None


def test_estimate_goal_eta_given_flat_rate_will_return_wrong_direction() -> None:
    eta = estimate_goal_eta(Decimal("70"), Decimal("65"), Decimal("0"), date(2026, 10, 1))
    assert eta.reason is GoalEtaReason.WRONG_DIRECTION


def test_estimate_goal_eta_given_gain_goal_and_gaining_will_return_range() -> None:
    eta = estimate_goal_eta(Decimal("70"), Decimal("73"), Decimal("-0.3"), date(2026, 10, 1))
    assert eta.reason is None
    assert eta.remaining_kg == Decimal("-3")
    assert eta.eta_earliest is not None
    assert eta.eta_latest is not None
    assert eta.eta_earliest < eta.eta_latest


def test_estimate_goal_eta_given_no_rate_will_return_insufficient_data() -> None:
    eta = estimate_goal_eta(Decimal("70"), Decimal("65"), None, date(2026, 10, 1))
    assert eta.reason is GoalEtaReason.INSUFFICIENT_DATA


def test_estimate_goal_eta_given_goal_reached_will_return_reason() -> None:
    eta = estimate_goal_eta(Decimal("65"), Decimal("65"), Decimal("0.3"), date(2026, 10, 1))
    assert eta.reason is GoalEtaReason.GOAL_REACHED


@pytest.mark.parametrize(
    ("trend", "target", "goal_type", "rate"),
    [
        (Decimal("64.2"), Decimal("65"), BodyGoalType.CUT, Decimal("0.3")),
        (Decimal("64.2"), Decimal("65"), BodyGoalType.CUT, None),
        (Decimal("66"), Decimal("65"), BodyGoalType.BULK, Decimal("-0.3")),
        (Decimal("66"), Decimal("65"), BodyGoalType.BULK, None),
    ],
)
def test_estimate_goal_eta_given_overshot_target_will_return_goal_reached(
    trend: Decimal,
    target: Decimal,
    goal_type: BodyGoalType,
    rate: Decimal | None,
) -> None:
    eta = estimate_goal_eta(trend, target, rate, date(2026, 10, 1), goal_type)
    assert eta.reason is GoalEtaReason.GOAL_REACHED
    assert eta.eta_earliest is None


@pytest.mark.parametrize("goal_type", [None, BodyGoalType.MAINTAIN])
def test_estimate_goal_eta_given_overshoot_without_direction_will_keep_wrong_direction(
    goal_type: BodyGoalType | None,
) -> None:
    eta = estimate_goal_eta(Decimal("64.2"), Decimal("65"), Decimal("0.3"), date(2026, 10, 1), goal_type)
    assert eta.reason is GoalEtaReason.WRONG_DIRECTION


def test_estimate_goal_eta_given_cut_and_still_above_target_will_return_range() -> None:
    eta = estimate_goal_eta(Decimal("70"), Decimal("65"), Decimal("0.5"), date(2026, 10, 1), BodyGoalType.CUT)
    assert eta.reason is None


@pytest.mark.unit
def test_estimate_goal_eta_given_near_zero_slope_will_report_insufficient_data_instead_of_overflow() -> None:
    eta = estimate_goal_eta(Decimal("80"), Decimal("70"), Decimal("0.000001"), date(2100, 12, 31))

    assert eta.reason is GoalEtaReason.INSUFFICIENT_DATA
    assert eta.eta_earliest is None
    assert eta.eta_latest is None
