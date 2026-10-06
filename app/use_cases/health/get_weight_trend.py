"""體重趨勢分析：協調 User（目標體重）與 BodyMetric（體重序列），純計算、不寫入 DB。"""

from datetime import date, timedelta
from decimal import Decimal

from app.features.health.constants import (
    WEIGHT_TREND_LONG_RATE_DAYS,
    WEIGHT_TREND_LOOKBACK_DAYS,
    WEIGHT_TREND_SHORT_RATE_DAYS,
    GoalEtaReason,
)
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.utils.weight_trend import (
    WeeklyStat,
    WeightSeries,
    build_ewma_trend,
    classify_rate,
    estimate_goal_eta,
    flag_deviation,
    is_plateau,
    regression_loss_rate_kg_per_week,
    weekly_stats,
    window_average,
)
from app.features.user.repositories import UserRepository
from app.shared.constants import BodyGoalType
from app.shared.numeric import decimal_round
from app.use_cases.health.schemas import (
    WeightTrendCurrent,
    WeightTrendDaily,
    WeightTrendGoal,
    WeightTrendParams,
    WeightTrendResponse,
    WeightTrendWeekly,
)

_PLACES = 2  # 與 body_metric_logs.weight Numeric(6, 2) 一致
_PERCENT = Decimal("100")


class GetWeightTrendUseCase:
    """體重趨勢分析 Use Case（唯讀）。

    查詢起日往前多撈 `WEIGHT_TREND_LOOKBACK_DAYS` 天，供 7 日視窗、回歸與停滯比較使用；
    回傳的 daily 僅涵蓋 start_date ~ end_date。
    """

    def __init__(self, user_repo: UserRepository, body_metric_repo: BodyMetricLogRepository) -> None:
        self.user_repo = user_repo
        self.body_metric_repo = body_metric_repo

    async def execute(self, user_id: int, params: WeightTrendParams) -> WeightTrendResponse:
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        profile = user.profile
        target = params.target_weight_kg
        if target is None:
            target = profile.target_weight_kg if profile is not None else None
        goal_type = BodyGoalType(profile.goal_type) if profile is not None else None

        fetch_start = params.start_date - timedelta(days=WEIGHT_TREND_LOOKBACK_DAYS)
        logs = await self.body_metric_repo.list_logs_in_range_asc(user_id, fetch_start, params.end_date)
        weights: WeightSeries = {log.record_date: log.weight for log in logs}
        trend = build_ewma_trend(weights, fetch_start, params.end_date)

        current = self._build_current(weights, trend.get(params.end_date), params.end_date)
        return WeightTrendResponse(
            daily=self._build_daily(weights, trend, params),
            weekly=[self._to_weekly(s) for s in weekly_stats(weights, params.start_date, params.end_date)],
            current=current,
            goal=self._build_goal(target, goal_type, trend.get(params.end_date), weights, params.end_date),
        )

    @staticmethod
    def _build_daily(
        weights: WeightSeries,
        trend: dict[date, Decimal],
        params: WeightTrendParams,
    ) -> list[WeightTrendDaily]:
        rows: list[WeightTrendDaily] = []
        day = params.start_date
        while day <= params.end_date:
            avg, _ = window_average(weights, day)
            weight = weights.get(day)
            prev_trend = trend.get(day - timedelta(days=1))
            deviation = weight - prev_trend if weight is not None and prev_trend is not None else None
            rows.append(
                WeightTrendDaily(
                    record_date=day,
                    weight=weight,
                    avg_7d=_round_opt(avg),
                    low_confidence=avg is None,
                    trend=_round_opt(trend.get(day)),
                    deviation=_round_opt(deviation),
                    flag=flag_deviation(deviation),
                )
            )
            day += timedelta(days=1)
        return rows

    @staticmethod
    def _build_current(weights: WeightSeries, trend_weight: Decimal | None, end: date) -> WeightTrendCurrent:
        avg_7d, _ = window_average(weights, end)
        rate_14 = regression_loss_rate_kg_per_week(weights, end, WEIGHT_TREND_SHORT_RATE_DAYS)
        rate_28 = regression_loss_rate_kg_per_week(weights, end, WEIGHT_TREND_LONG_RATE_DAYS)
        rate_pct = rate_28 / trend_weight * _PERCENT if rate_28 is not None and trend_weight else None
        return WeightTrendCurrent(
            trend_weight=_round_opt(trend_weight),
            avg_7d=_round_opt(avg_7d),
            rate_14d_kg_per_week=_round_opt(rate_14),
            rate_28d_kg_per_week=_round_opt(rate_28),
            rate_pct_per_week=_round_opt(rate_pct),
            rate_class=classify_rate(rate_pct) if rate_pct is not None else None,
            is_plateau=is_plateau(weights, end),
        )

    @staticmethod
    def _build_goal(
        target: Decimal | None,
        goal_type: BodyGoalType | None,
        trend_weight: Decimal | None,
        weights: WeightSeries,
        end: date,
    ) -> WeightTrendGoal | None:
        if target is None:
            return None
        if trend_weight is None:
            return WeightTrendGoal(
                target=target,
                remaining_kg=None,
                eta_earliest=None,
                eta_latest=None,
                reason=GoalEtaReason.NO_TREND_WEIGHT,
            )
        rate_28 = regression_loss_rate_kg_per_week(weights, end, WEIGHT_TREND_LONG_RATE_DAYS)
        eta = estimate_goal_eta(trend_weight, target, rate_28, end, goal_type)
        return WeightTrendGoal(
            target=target,
            remaining_kg=decimal_round(eta.remaining_kg, _PLACES),
            eta_earliest=eta.eta_earliest,
            eta_latest=eta.eta_latest,
            reason=eta.reason,
        )

    @staticmethod
    def _to_weekly(stat: WeeklyStat) -> WeightTrendWeekly:
        return WeightTrendWeekly(
            week_start=stat.week_start,
            avg=decimal_round(stat.avg, _PLACES),
            min=stat.min,
            max=stat.max,
            count=stat.count,
            change_kg=_round_opt(stat.change_kg),
            change_pct=_round_opt(stat.change_pct),
            low_confidence=stat.low_confidence,
        )


def _round_opt(value: Decimal | None) -> Decimal | None:
    return decimal_round(value, _PLACES) if value is not None else None
