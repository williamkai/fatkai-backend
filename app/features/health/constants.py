from decimal import Decimal
from enum import StrEnum

BODY_METRIC_MAX_DIGITS = 6
BODY_METRIC_PLACES = 2
BODY_METRIC_MAX = Decimal("9999.99")

METABOLIC_MAX = Decimal("999999.99")
TARGET_CALORIES_MAX = Decimal("99999999")

# --- 體重趨勢分析 ---
# 前端 PWA 本機優先模式會自行重算同一組規則（前端 weightTrendCompute.ts，見 known-design §77）。
# 改動本區常數或 utils/weight_trend.py 規則後，須 `make weight-trend-golden out=PATH` 重產黃金資料並同步前端。
WEIGHT_TREND_MIN_SAMPLES = 4  # 視窗／週／回歸的最低有效筆數，未達則標 low_confidence 或回 null
WEIGHT_TREND_AVG_WINDOW_DAYS = 7  # 移動平均視窗（含當天往前，日曆天）
WEIGHT_TREND_EWMA_ALPHA = Decimal("0.1")  # trend = prev + alpha × (weight - prev)
WEIGHT_TREND_FLUCTUATION_KG = Decimal("1.0")  # |體重 - 前一日趨勢| 超過此值標 likely_water_fluctuation
WEIGHT_TREND_PLATEAU_LOOKBACK_DAYS = 21  # 停滯比較：今日 7 日平均 vs 21 天前 7 日平均
WEIGHT_TREND_PLATEAU_TOLERANCE_KG = Decimal("0.2")
WEIGHT_TREND_SHORT_RATE_DAYS = 14  # 短期回歸視窗
WEIGHT_TREND_LONG_RATE_DAYS = 28  # 長期回歸視窗（速度分類與 ETA 使用）
WEIGHT_TREND_LOOKBACK_DAYS = 28  # 查詢區間起日往前多撈的天數，供視窗／回歸／停滯比較
WEIGHT_TREND_ETA_SPEED_BAND = Decimal("0.2")  # ETA 以 ±20% 速度給日期範圍

# 速度分類界線（%體重/週，減重為正）
WEIGHT_RATE_VERY_SLOW_PCT = Decimal("0.25")
WEIGHT_RATE_SLOW_PCT = Decimal("0.5")
WEIGHT_RATE_MODERATE_PCT = Decimal("1.0")


class WeightRateClass(StrEnum):
    """體重變化速度分類（依 %體重/週；gaining 代表體重上升）。"""

    GAINING = "gaining"
    VERY_SLOW = "very_slow"
    SLOW = "slow"
    MODERATE = "moderate"
    FAST = "fast"


class WeightDayFlag(StrEnum):
    """單日體重標註。"""

    LIKELY_WATER_FLUCTUATION = "likely_water_fluctuation"


class GoalEtaReason(StrEnum):
    """無法給出目標預估的原因。"""

    NO_TREND_WEIGHT = "no_trend_weight"
    INSUFFICIENT_DATA = "insufficient_data"
    WRONG_DIRECTION = "wrong_direction"
    GOAL_REACHED = "goal_reached"
