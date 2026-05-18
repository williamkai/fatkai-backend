"""綜合分析：熱量平衡與體重推估（跨 nutrition / health / user）。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.features.health.models import BodyMetricLog
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.utils import calorie_target_from_snapshot
from app.features.nutrition.repositories import DietLogRepository
from app.features.user.repositories import UserRepository
from app.shared.constants import KCAL_PER_KG_FAT, GoalType
from app.use_cases.insights.schemas import (
    ConsumedSource,
    EnergyBalanceInsightsParams,
    EnergyBalanceInsightsResponse,
    InsightsDailyPoint,
    InsightsEnergySummary,
    InsightsEnergyTrack,
    InsightsGoalProgress,
    InsightsGoalStatus,
    InsightsMeta,
    InsightsReference,
    InsightsReferenceTrack,
    InsightsVerdict,
    InsightsVerdictStatus,
    InsightsWeightSummary,
)


@dataclass(frozen=True, slots=True)
class _EffectiveWindow:
    query_start: date
    query_end: date
    effective_start: date
    effective_end: date
    effective_calendar_days: int
    body_logs_in_query: list[BodyMetricLog]
    first_body_date: date | None
    last_body_date: date | None
    days_after_last_body: int
    can_compare_weight: bool
    can_compute_energy: bool


@dataclass(frozen=True, slots=True)
class _TargetSnapshot:
    target_kcal: float | None
    target_body_record_date: date | None


@dataclass(frozen=True, slots=True)
class _ConsumedMaps:
    consumed_by_date: dict[date, float]
    avg_consumed_kcal: float | None
    diet_recorded_days: int
    diet_imputed_days: int


class GetEnergyBalanceInsightsUseCase:
    """協調飲食日加總、體態 LOCF 與 profile，組裝綜合分析回應。"""

    def __init__(
        self,
        user_repo: UserRepository,
        diet_log_repo: DietLogRepository,
        body_metric_repo: BodyMetricLogRepository,
    ) -> None:
        self.user_repo = user_repo
        self.diet_log_repo = diet_log_repo
        self.body_metric_repo = body_metric_repo

    async def execute(
        self,
        user_id: int,
        params: EnergyBalanceInsightsParams,
    ) -> EnergyBalanceInsightsResponse:
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        profile = user.profile
        goal_type = GoalType(profile.goal_type) if profile else GoalType.MAINTAIN

        body_in_query, body_for_locf = await asyncio.gather(
            self.body_metric_repo.list_logs_in_range_asc(
                user_id=user_id,
                start_date=params.start_date,
                end_date=params.end_date,
            ),
            self.body_metric_repo.list_logs_up_to_asc(user_id=user_id, end_date=params.end_date),
        )

        window = _resolve_effective_window(params.start_date, params.end_date, body_in_query)

        diet_rows = await self.diet_log_repo.get_daily_summary_rows(
            user_id=user_id,
            start_date=window.effective_start,
            end_date=params.end_date,
        )
        effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
        locf = _build_locf_series(body_for_locf, effective_days)
        window = _apply_can_compute_energy(window, effective_days, locf)

        consumed_maps = _build_consumed_maps(diet_rows, window)
        daily, diet_imputed_days = _build_daily_points(window, locf, consumed_maps, body_in_query)
        consumed_maps = _ConsumedMaps(
            consumed_by_date=consumed_maps.consumed_by_date,
            avg_consumed_kcal=consumed_maps.avg_consumed_kcal,
            diet_recorded_days=consumed_maps.diet_recorded_days,
            diet_imputed_days=diet_imputed_days,
        )

        energy = _summarize_energy(daily) if window.can_compute_energy else None
        weight = _summarize_weight(window, daily, body_in_query)
        reference = _summarize_reference(energy, weight) if energy else None
        goal_progress = (
            _build_goal_progress(
                goal_type=goal_type,
                target_weight_kg=profile.target_weight_kg,
                weight=weight,
                window=window,
            )
            if profile and profile.target_weight_kg is not None and weight
            else None
        )
        meta = _build_meta(params, window, consumed_maps, goal_type)
        verdict = _build_verdict(meta=meta, energy=energy, goal_type=goal_type)

        return EnergyBalanceInsightsResponse(
            meta=meta,
            weight=weight,
            energy=energy,
            reference=reference,
            goal_progress=goal_progress,
            verdict=verdict,
            daily=daily,
        )


def _iter_calendar_days(start: date, end: date) -> list[date]:
    if end < start:
        return []
    days: list[date] = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def _resolve_effective_window(
    query_start: date,
    query_end: date,
    body_logs_in_query: list[BodyMetricLog],
) -> _EffectiveWindow:
    first_body_date = body_logs_in_query[0].record_date if body_logs_in_query else None
    last_body_date = body_logs_in_query[-1].record_date if body_logs_in_query else None
    effective_start = max(query_start, first_body_date) if first_body_date else query_start
    effective_end = query_end
    effective_calendar_days = (effective_end - effective_start).days + 1 if effective_end >= effective_start else 0
    days_after_last_body = (
        (effective_end - last_body_date).days if last_body_date and effective_end > last_body_date else 0
    )
    return _EffectiveWindow(
        query_start=query_start,
        query_end=query_end,
        effective_start=effective_start,
        effective_end=effective_end,
        effective_calendar_days=effective_calendar_days,
        body_logs_in_query=body_logs_in_query,
        first_body_date=first_body_date,
        last_body_date=last_body_date,
        days_after_last_body=days_after_last_body,
        can_compare_weight=len(body_logs_in_query) >= 2,
        can_compute_energy=False,
    )


def _apply_can_compute_energy(
    window: _EffectiveWindow,
    effective_days: list[date],
    locf: dict[date, _TargetSnapshot],
) -> _EffectiveWindow:
    if not effective_days:
        return window
    can_compute = all((snap := locf.get(day)) is not None and snap.target_kcal is not None for day in effective_days)
    return _EffectiveWindow(
        query_start=window.query_start,
        query_end=window.query_end,
        effective_start=window.effective_start,
        effective_end=window.effective_end,
        effective_calendar_days=window.effective_calendar_days,
        body_logs_in_query=window.body_logs_in_query,
        first_body_date=window.first_body_date,
        last_body_date=window.last_body_date,
        days_after_last_body=window.days_after_last_body,
        can_compare_weight=window.can_compare_weight,
        can_compute_energy=can_compute,
    )


def _build_locf_series(
    body_logs_sorted: list[BodyMetricLog],
    days: list[date],
) -> dict[date, _TargetSnapshot]:
    if not body_logs_sorted or not days:
        return {}
    result: dict[date, _TargetSnapshot] = {}
    idx = 0
    current: BodyMetricLog | None = None
    for day in days:
        while idx < len(body_logs_sorted) and body_logs_sorted[idx].record_date <= day:
            current = body_logs_sorted[idx]
            idx += 1
        if current is None:
            continue
        result[day] = _TargetSnapshot(
            target_kcal=calorie_target_from_snapshot(current.target_calories, current.tdee),
            target_body_record_date=current.record_date,
        )
    return result


def _build_consumed_maps(
    diet_rows: list[dict[str, Any]],
    window: _EffectiveWindow,
) -> _ConsumedMaps:
    consumed_by_date: dict[date, float] = {}
    for row in diet_rows:
        target_date = row["target_date"]
        if window.effective_start <= target_date <= window.effective_end:
            consumed_by_date[target_date] = float(row["total_calories"])

    recorded_values = list(consumed_by_date.values())
    avg_consumed = round(sum(recorded_values) / len(recorded_values), 2) if recorded_values else None

    return _ConsumedMaps(
        consumed_by_date=consumed_by_date,
        avg_consumed_kcal=avg_consumed,
        diet_recorded_days=len(consumed_by_date),
        diet_imputed_days=0,
    )


def _build_daily_points(
    window: _EffectiveWindow,
    locf: dict[date, _TargetSnapshot],
    consumed_maps: _ConsumedMaps,
    body_logs_in_query: list[BodyMetricLog],
) -> tuple[list[InsightsDailyPoint], int]:
    body_by_date = {log.record_date: log for log in body_logs_in_query}
    start_weight: float | None = body_logs_in_query[0].weight if body_logs_in_query else None
    last_body_date = window.last_body_date

    points: list[InsightsDailyPoint] = []
    cum_adjusted_balance = 0.0
    imputed_count = 0

    for day in _iter_calendar_days(window.effective_start, window.effective_end):
        snap = locf.get(day)
        target_kcal = snap.target_kcal if snap else None
        target_body_date = snap.target_body_record_date if snap else None

        consumed_kcal: float | None
        consumed_source: ConsumedSource | None
        if day in consumed_maps.consumed_by_date:
            consumed_kcal = consumed_maps.consumed_by_date[day]
            consumed_source = ConsumedSource.RECORDED
        elif consumed_maps.avg_consumed_kcal is not None and target_kcal is not None:
            consumed_kcal = consumed_maps.avg_consumed_kcal
            consumed_source = ConsumedSource.IMPUTED
            imputed_count += 1
        else:
            consumed_kcal = None
            consumed_source = None

        balance_kcal: float | None = None
        if consumed_kcal is not None and target_kcal is not None:
            balance_kcal = round(consumed_kcal - target_kcal, 2)
            cum_adjusted_balance += balance_kcal

        weight_kg = body_by_date[day].weight if day in body_by_date else None
        projected_weight_kg: float | None = None
        if start_weight is not None and window.can_compute_energy:
            projected_weight_kg = round(
                start_weight - cum_adjusted_balance / KCAL_PER_KG_FAT,
                2,
            )

        is_after_last_body = last_body_date is not None and day > last_body_date

        points.append(
            InsightsDailyPoint(
                target_date=day,
                consumed_kcal=consumed_kcal,
                consumed_source=consumed_source,
                target_kcal=target_kcal,
                target_body_record_date=target_body_date,
                is_after_last_body=is_after_last_body,
                balance_kcal=balance_kcal,
                weight_kg=weight_kg,
                projected_weight_kg=projected_weight_kg,
            )
        )

    return points, imputed_count


def _build_meta(
    params: EnergyBalanceInsightsParams,
    window: _EffectiveWindow,
    consumed_maps: _ConsumedMaps,
    goal_type: GoalType,
) -> InsightsMeta:
    coverage: float | None = None
    if window.effective_calendar_days > 0:
        coverage = round(consumed_maps.diet_recorded_days / window.effective_calendar_days, 4)

    return InsightsMeta(
        query_start_date=params.start_date,
        query_end_date=params.end_date,
        effective_start_date=window.effective_start,
        effective_end_date=window.effective_end,
        effective_calendar_days=window.effective_calendar_days,
        diet_recorded_days=consumed_maps.diet_recorded_days,
        diet_imputed_days=consumed_maps.diet_imputed_days,
        diet_coverage_ratio=coverage,
        body_record_count=len(window.body_logs_in_query),
        last_body_record_date=window.last_body_date,
        days_after_last_body=window.days_after_last_body,
        avg_consumed_kcal=consumed_maps.avg_consumed_kcal,
        can_compute_energy=window.can_compute_energy,
        can_compare_weight=window.can_compare_weight,
        goal_type=goal_type,
    )


def _summarize_energy(daily: list[InsightsDailyPoint]) -> InsightsEnergySummary:
    recorded = _summarize_energy_track(
        daily,
        include_imputed=False,
    )
    adjusted = _summarize_energy_track(
        daily,
        include_imputed=True,
    )
    return InsightsEnergySummary(recorded=recorded, adjusted=adjusted)


def _summarize_energy_track(
    daily: list[InsightsDailyPoint],
    *,
    include_imputed: bool,
) -> InsightsEnergyTrack | None:
    total_consumed = 0.0
    total_target = 0.0
    total_balance = 0.0
    days_included = 0

    for point in daily:
        if point.balance_kcal is None or point.consumed_kcal is None or point.target_kcal is None:
            continue
        if not include_imputed and point.consumed_source != ConsumedSource.RECORDED:
            continue
        days_included += 1
        total_consumed += point.consumed_kcal
        total_target += point.target_kcal
        total_balance += point.balance_kcal

    if days_included == 0:
        return None

    return InsightsEnergyTrack(
        days_included=days_included,
        total_consumed_kcal=round(total_consumed, 2),
        total_target_kcal=round(total_target, 2),
        total_balance_kcal=round(total_balance, 2),
        avg_balance_per_day=round(total_balance / days_included, 2),
    )


def _summarize_weight(
    window: _EffectiveWindow,
    daily: list[InsightsDailyPoint],
    body_logs_in_query: list[BodyMetricLog],
) -> InsightsWeightSummary | None:
    if not window.can_compare_weight or not body_logs_in_query:
        return None

    first = body_logs_in_query[0]
    last = body_logs_in_query[-1]
    projected_weight = daily[-1].projected_weight_kg if daily else None
    if projected_weight is None:
        projected_weight = last.weight

    measured_span_days = (last.record_date - first.record_date).days
    full_span_days = (window.effective_end - first.record_date).days

    return InsightsWeightSummary(
        first_body_date=first.record_date,
        last_body_date=last.record_date,
        start_weight_kg=first.weight,
        last_measured_weight_kg=last.weight,
        measured_change_kg=round(last.weight - first.weight, 2),
        projected_weight_kg=projected_weight,
        projected_change_kg=round(projected_weight - first.weight, 2),
        measured_span_days=measured_span_days,
        full_span_days=full_span_days,
    )


def _summarize_reference(
    energy: InsightsEnergySummary,
    weight: InsightsWeightSummary | None,
) -> InsightsReference:
    projected_change = weight.projected_change_kg if weight else None

    def track_from_energy(track: InsightsEnergyTrack | None) -> InsightsReferenceTrack | None:
        if track is None:
            return None
        estimated = round(-track.total_balance_kcal / KCAL_PER_KG_FAT, 2)
        delta: float | None = None
        if projected_change is not None:
            delta = round(projected_change - estimated, 2)
        return InsightsReferenceTrack(
            estimated_change_kg=estimated,
            delta_kg=delta,
        )

    return InsightsReference(
        recorded=track_from_energy(energy.recorded),
        adjusted=track_from_energy(energy.adjusted),
    )


def _build_goal_progress(
    *,
    goal_type: GoalType,
    target_weight_kg: float,
    weight: InsightsWeightSummary,
    window: _EffectiveWindow,
) -> InsightsGoalProgress:
    remaining = _remaining_kg(goal_type, target_weight_kg, weight.projected_weight_kg)
    goal_status = _goal_status(goal_type, target_weight_kg, weight.projected_weight_kg)

    progress_ratio: float | None = None
    if goal_type == GoalType.CUT and weight.start_weight_kg > target_weight_kg:
        denom = weight.start_weight_kg - target_weight_kg
        progress_ratio = round((weight.start_weight_kg - weight.projected_weight_kg) / denom, 4)
    elif goal_type == GoalType.BULK and weight.start_weight_kg < target_weight_kg:
        denom = target_weight_kg - weight.start_weight_kg
        progress_ratio = round((weight.projected_weight_kg - weight.start_weight_kg) / denom, 4)

    rate_weight: float | None = None
    if weight.measured_span_days > 0:
        rate_weight = round(
            weight.measured_change_kg / (weight.measured_span_days / 7),
            4,
        )

    rate_energy: float | None = None
    if weight.full_span_days > 0:
        rate_energy = round(
            weight.projected_change_kg / (weight.full_span_days / 7),
            4,
        )

    eta_weeks_weight = _eta_weeks(remaining, rate_weight, goal_status)
    eta_weeks_energy = _eta_weeks(remaining, rate_energy, goal_status)

    return InsightsGoalProgress(
        goal_status=goal_status,
        target_weight_kg=target_weight_kg,
        start_weight_kg=weight.start_weight_kg,
        last_measured_weight_kg=weight.last_measured_weight_kg,
        projected_weight_kg=weight.projected_weight_kg,
        remaining_kg=remaining,
        progress_ratio=progress_ratio,
        rate_from_weight_kg_per_week=rate_weight,
        rate_from_energy_kg_per_week=rate_energy,
        eta_weeks_from_weight=eta_weeks_weight,
        eta_weeks_from_energy=eta_weeks_energy,
        eta_date_from_weight=_eta_date(window.effective_end, eta_weeks_weight),
        eta_date_from_energy=_eta_date(window.effective_end, eta_weeks_energy),
    )


def _remaining_kg(goal_type: GoalType, target_weight_kg: float, projected_weight_kg: float) -> float:
    if goal_type == GoalType.CUT:
        return round(projected_weight_kg - target_weight_kg, 2)
    if goal_type == GoalType.BULK:
        return round(target_weight_kg - projected_weight_kg, 2)
    return round(abs(projected_weight_kg - target_weight_kg), 2)


def _goal_status(goal_type: GoalType, target_weight_kg: float, projected_weight_kg: float) -> InsightsGoalStatus:
    if goal_type == GoalType.CUT and projected_weight_kg <= target_weight_kg:
        return InsightsGoalStatus.REACHED
    if goal_type == GoalType.BULK and projected_weight_kg >= target_weight_kg:
        return InsightsGoalStatus.REACHED
    if goal_type == GoalType.MAINTAIN and abs(projected_weight_kg - target_weight_kg) < 0.1:
        return InsightsGoalStatus.REACHED
    return InsightsGoalStatus.IN_PROGRESS


def _eta_weeks(
    remaining_kg: float,
    rate_kg_per_week: float | None,
    goal_status: InsightsGoalStatus,
) -> float | None:
    if goal_status == InsightsGoalStatus.REACHED:
        return None
    if rate_kg_per_week is None or rate_kg_per_week == 0:
        return None
    if remaining_kg <= 0:
        return None
    if (remaining_kg > 0) != (rate_kg_per_week > 0):
        return None
    return round(remaining_kg / rate_kg_per_week, 2)


def _eta_date(effective_end: date, eta_weeks: float | None) -> date | None:
    if eta_weeks is None:
        return None
    return effective_end + timedelta(days=int(eta_weeks * 7))


def _verdict_for_goal(goal_type: GoalType, avg_balance: float) -> InsightsVerdict:
    """依 goal_type 與區間平均熱量差判定總評（初版規則，日後可擴充）。"""
    rules: dict[GoalType, list[tuple[bool, InsightsVerdictStatus, str]]] = {
        GoalType.CUT: [
            (avg_balance < 0, InsightsVerdictStatus.ON_TRACK, "CUT_DEFICIT_OK"),
            (avg_balance > 50, InsightsVerdictStatus.OFF_TRACK, "CUT_SURPLUS"),
        ],
        GoalType.BULK: [
            (avg_balance > 0, InsightsVerdictStatus.ON_TRACK, "BULK_SURPLUS_OK"),
            (avg_balance < -50, InsightsVerdictStatus.OFF_TRACK, "BULK_DEFICIT"),
        ],
        GoalType.MAINTAIN: [
            (abs(avg_balance) <= 100, InsightsVerdictStatus.ON_TRACK, "MAINTAIN_BALANCED"),
        ],
    }
    default_codes: dict[GoalType, str] = {
        GoalType.CUT: "CUT_NEAR_MAINTENANCE",
        GoalType.BULK: "BULK_NEAR_MAINTENANCE",
        GoalType.MAINTAIN: "MAINTAIN_DRIFT",
    }
    for matched, status, code in rules.get(goal_type, []):
        if matched:
            return InsightsVerdict(status=status, code=code)
    return InsightsVerdict(status=InsightsVerdictStatus.MIXED, code=default_codes[goal_type])


def _build_verdict(
    *,
    meta: InsightsMeta,
    energy: InsightsEnergySummary | None,
    goal_type: GoalType,
) -> InsightsVerdict:
    if meta.body_record_count == 0:
        return InsightsVerdict(
            status=InsightsVerdictStatus.INSUFFICIENT_DATA,
            code="INSUFFICIENT_BODY_METRIC",
        )
    if not meta.can_compute_energy or energy is None or energy.adjusted is None:
        return InsightsVerdict(
            status=InsightsVerdictStatus.INSUFFICIENT_DATA,
            code="INSUFFICIENT_ENERGY",
        )
    return _verdict_for_goal(goal_type, energy.adjusted.avg_balance_per_day)
