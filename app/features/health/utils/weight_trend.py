"""體重趨勢純計算：移動平均、EWMA、回歸速度、分類、停滯、波動、週統計、目標預估。

所有函式不碰 DB；體重序列以 `{record_date: weight}` 表示（一天最多一筆）。
業務數字全程 Decimal，不使用 float 正規化。
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.features.health.constants import (
    WEIGHT_RATE_MODERATE_PCT,
    WEIGHT_RATE_SLOW_PCT,
    WEIGHT_RATE_VERY_SLOW_PCT,
    WEIGHT_TREND_AVG_WINDOW_DAYS,
    WEIGHT_TREND_ETA_SPEED_BAND,
    WEIGHT_TREND_EWMA_ALPHA,
    WEIGHT_TREND_FLUCTUATION_KG,
    WEIGHT_TREND_MIN_SAMPLES,
    WEIGHT_TREND_PLATEAU_LOOKBACK_DAYS,
    WEIGHT_TREND_PLATEAU_TOLERANCE_KG,
    GoalEtaReason,
    WeightDayFlag,
    WeightRateClass,
)
from app.shared.constants import BodyGoalType
from app.shared.numeric import decimal_round

WeightSeries = dict[date, Decimal]

_DAYS_PER_WEEK = 7
_PERCENT = Decimal("100")
_ONE = Decimal("1")


@dataclass(frozen=True)
class WeeklyStat:
    """單週統計（週一為起點）；change 為與上週平均的差，上週無紀錄時為 None。"""

    week_start: date
    avg: Decimal
    min: Decimal
    max: Decimal
    count: int
    change_kg: Decimal | None
    change_pct: Decimal | None
    low_confidence: bool


@dataclass(frozen=True)
class GoalEta:
    """目標預估；reason 非 None 代表無法預估，此時日期皆為 None。"""

    remaining_kg: Decimal
    eta_earliest: date | None
    eta_latest: date | None
    reason: GoalEtaReason | None


def window_average(
    weights: WeightSeries,
    day: date,
    window_days: int = WEIGHT_TREND_AVG_WINDOW_DAYS,
) -> tuple[Decimal | None, int]:
    """含 day 往前 window_days 個日曆天內有紀錄者的平均；筆數不足門檻時平均為 None。"""
    values = [weights[d] for d in _days_back(day, window_days) if d in weights]
    if len(values) < WEIGHT_TREND_MIN_SAMPLES:
        return None, len(values)
    return sum(values, Decimal("0")) / len(values), len(values)


def build_ewma_trend(weights: WeightSeries, start: date, end: date) -> dict[date, Decimal]:
    """自首筆紀錄起遞推 EWMA，回傳 start~end 每日趨勢；缺紀錄日沿用前一日，首筆紀錄前無值。"""
    if not weights:
        return {}
    first = min(weights)
    trend: dict[date, Decimal] = {}
    current: Decimal | None = None
    day = min(first, start)
    while day <= end:
        if day in weights:
            current = weights[day] if current is None else current + WEIGHT_TREND_EWMA_ALPHA * (weights[day] - current)
        if current is not None and day >= start:
            trend[day] = current
        day += timedelta(days=1)
    return trend


def flag_deviation(deviation: Decimal | None) -> WeightDayFlag | None:
    """單日偏離趨勢超過門檻時標註可能為水分波動。"""
    if deviation is not None and abs(deviation) > WEIGHT_TREND_FLUCTUATION_KG:
        return WeightDayFlag.LIKELY_WATER_FLUCTUATION
    return None


def regression_loss_rate_kg_per_week(weights: WeightSeries, end: date, window_days: int) -> Decimal | None:
    """end 往前 window_days 天內的最小平方法斜率；減重為正、增重為負（kg/週）。

    有效點數不足或日期無變異時回傳 None。
    """
    points = [(Decimal((d - end).days), weights[d]) for d in _days_back(end, window_days) if d in weights]
    if len(points) < WEIGHT_TREND_MIN_SAMPLES:
        return None
    n = Decimal(len(points))
    mean_x = sum((x for x, _ in points), Decimal("0")) / n
    mean_y = sum((y for _, y in points), Decimal("0")) / n
    var_x = sum(((x - mean_x) ** 2 for x, _ in points), Decimal("0"))
    if var_x == 0:
        return None
    cov = sum(((x - mean_x) * (y - mean_y) for x, y in points), Decimal("0"))
    return -(cov / var_x) * _DAYS_PER_WEEK


def classify_rate(pct_per_week: Decimal) -> WeightRateClass:
    """依 %體重/週（減重為正）分類；< 0 為 gaining。"""
    if pct_per_week < 0:
        return WeightRateClass.GAINING
    if pct_per_week < WEIGHT_RATE_VERY_SLOW_PCT:
        return WeightRateClass.VERY_SLOW
    if pct_per_week < WEIGHT_RATE_SLOW_PCT:
        return WeightRateClass.SLOW
    if pct_per_week <= WEIGHT_RATE_MODERATE_PCT:
        return WeightRateClass.MODERATE
    return WeightRateClass.FAST


def is_plateau(weights: WeightSeries, today: date) -> bool:
    """今日 7 日平均 ≥ 21 天前 7 日平均 - 容許值 才算停滯；任一端資料不足一律 False。"""
    current, _ = window_average(weights, today)
    earlier, _ = window_average(weights, today - timedelta(days=WEIGHT_TREND_PLATEAU_LOOKBACK_DAYS))
    if current is None or earlier is None:
        return False
    return current >= earlier - WEIGHT_TREND_PLATEAU_TOLERANCE_KG


def weekly_stats(weights: WeightSeries, start: date, end: date) -> list[WeeklyStat]:
    """start~end 涵蓋的每個週（週一起算）統計；整週紀錄皆納入，含 start 之前的同週資料。"""
    result: list[WeeklyStat] = []
    week_start = _week_start(start)
    while week_start <= end:
        stat = _week_stat(weights, week_start)
        if stat is not None:
            result.append(stat)
        week_start += timedelta(days=_DAYS_PER_WEEK)
    return result


def estimate_goal_eta(
    trend_weight: Decimal,
    target: Decimal,
    loss_rate_kg_per_week: Decimal | None,
    today: date,
    goal_type: BodyGoalType | None = None,
) -> GoalEta:
    """以回歸速度 ±20% 預估達標日期範圍；方向不符或資料不足時回傳原因。

    已達成：趨勢體重剛好等於目標，或依目標類型已越過目標（cut：趨勢 ≤ 目標；bulk：趨勢 ≥ 目標）。
    沒有目標類型（或 maintain）時無法判斷方向，只認「剛好等於」。
    """
    remaining = trend_weight - target
    if remaining == 0 or _is_overshot(remaining, goal_type):
        return GoalEta(remaining, None, None, GoalEtaReason.GOAL_REACHED)
    if loss_rate_kg_per_week is None:
        return GoalEta(remaining, None, None, GoalEtaReason.INSUFFICIENT_DATA)
    if remaining * loss_rate_kg_per_week <= 0:
        return GoalEta(remaining, None, None, GoalEtaReason.WRONG_DIRECTION)
    fast = remaining / (loss_rate_kg_per_week * (_ONE + WEIGHT_TREND_ETA_SPEED_BAND))
    slow = remaining / (loss_rate_kg_per_week * (_ONE - WEIGHT_TREND_ETA_SPEED_BAND))
    try:
        return GoalEta(remaining, _date_after_weeks(today, fast), _date_after_weeks(today, slow), None)
    except OverflowError:
        # 回歸斜率趨近 0 時預估週數大到超出 date 上限；視為無法預估，而非讓請求變成 500
        return GoalEta(remaining, None, None, GoalEtaReason.INSUFFICIENT_DATA)


def _is_overshot(remaining: Decimal, goal_type: BodyGoalType | None) -> bool:
    """remaining = 趨勢體重 - 目標體重；cut 要往下、bulk 要往上，越過目標即視為達成。"""
    if goal_type is BodyGoalType.CUT:
        return remaining <= 0
    if goal_type is BodyGoalType.BULK:
        return remaining >= 0
    return False


def _days_back(day: date, window_days: int) -> list[date]:
    """含 day 往前共 window_days 個日曆天。"""
    return [day - timedelta(days=i) for i in range(window_days)]


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _week_values(weights: WeightSeries, week_start: date) -> list[Decimal]:
    return [weights[d] for d in (week_start + timedelta(days=i) for i in range(_DAYS_PER_WEEK)) if d in weights]


def _week_stat(weights: WeightSeries, week_start: date) -> WeeklyStat | None:
    values = _week_values(weights, week_start)
    if not values:
        return None
    avg = sum(values, Decimal("0")) / len(values)
    previous = _week_values(weights, week_start - timedelta(days=_DAYS_PER_WEEK))
    change_kg: Decimal | None = None
    change_pct: Decimal | None = None
    if previous:
        prev_avg = sum(previous, Decimal("0")) / len(previous)
        change_kg = avg - prev_avg
        change_pct = change_kg / prev_avg * _PERCENT
    return WeeklyStat(
        week_start=week_start,
        avg=avg,
        min=min(values),
        max=max(values),
        count=len(values),
        change_kg=change_kg,
        change_pct=change_pct,
        low_confidence=len(values) < WEIGHT_TREND_MIN_SAMPLES,
    )


def _date_after_weeks(today: date, weeks: Decimal) -> date:
    days = int(decimal_round(weeks * _DAYS_PER_WEEK, 0))
    return today + timedelta(days=days)
