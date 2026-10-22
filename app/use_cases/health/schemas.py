"""體重趨勢分析（跨 health / user）— 聚合 DTO：查詢參數與回應結構。"""

from datetime import date
from typing import Self

from pydantic import Field, model_validator

from app.features.health.constants import BODY_METRIC_MAX, GoalEtaReason, WeightDayFlag, WeightRateClass
from app.features.health.schemas._decimal_types import BodyMetricApiDecimal
from app.shared.base_schema import AutoSchema
from app.shared.date_range import SupportedDate, validate_date_range_order
from app.shared.numeric import ApiDecimal

_MAX_SPAN_DAYS = 366


class WeightTrendParams(AutoSchema):
    """[查詢參數] 體重趨勢分析區間（台北曆日）。"""

    start_date: SupportedDate = Field(..., title="起始日期", description="YYYY-MM-DD（含）")
    end_date: SupportedDate = Field(
        ..., title="結束日期", description="YYYY-MM-DD（含）；current 與目標預估以此日為基準"
    )
    target_weight_kg: BodyMetricApiDecimal | None = Field(
        None,
        gt=0,
        le=BODY_METRIC_MAX,
        title="目標體重覆寫",
        description="未填則使用個人檔案的 target_weight_kg；兩者皆無時不回傳 goal",
    )

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        validate_date_range_order(self.start_date, self.end_date)
        if (self.end_date - self.start_date).days + 1 > _MAX_SPAN_DAYS:
            raise ValueError("查詢區間不可超過 366 個曆日")
        return self


class WeightTrendDaily(AutoSchema):
    """區間內每個曆日一筆（無紀錄日 weight 為 null，trend 沿用前一日）。"""

    record_date: date = Field(..., description="曆日")
    weight: ApiDecimal | None = Field(None, description="當日實測體重 (kg)，無紀錄為 null")
    avg_7d: ApiDecimal | None = Field(None, description="含當日往前 7 個曆日的平均 (kg)；有效筆數不足 4 筆為 null")
    low_confidence: bool = Field(..., description="7 日視窗有效筆數不足 4 筆")
    trend: ApiDecimal | None = Field(None, description="EWMA 趨勢體重 (kg)；首筆紀錄前為 null")
    deviation: ApiDecimal | None = Field(None, description="當日體重 − 前一日趨勢 (kg)；無法計算為 null")
    flag: WeightDayFlag | None = Field(None, description="|deviation| 超過 1.0 kg 時為 likely_water_fluctuation")


class WeightTrendWeekly(AutoSchema):
    """每週統計（週一為起點）。"""

    week_start: date = Field(..., description="該週週一")
    avg: ApiDecimal = Field(..., description="週平均 (kg)")
    min: ApiDecimal = Field(..., description="週最低 (kg)")
    max: ApiDecimal = Field(..., description="週最高 (kg)")
    count: int = Field(..., description="該週紀錄筆數（整週，含查詢起日之前的同週資料）")
    change_kg: ApiDecimal | None = Field(None, description="與上週平均的差 (kg)；上週無紀錄為 null")
    change_pct: ApiDecimal | None = Field(None, description="與上週平均的差 (%)；上週無紀錄為 null")
    low_confidence: bool = Field(..., description="該週紀錄不足 4 筆")


class WeightTrendCurrent(AutoSchema):
    """以 end_date 為基準的目前狀態；資料不足的欄位為 null。"""

    trend_weight: ApiDecimal | None = Field(None, description="趨勢體重 (kg)")
    avg_7d: ApiDecimal | None = Field(None, description="7 日平均 (kg)")
    rate_14d_kg_per_week: ApiDecimal | None = Field(None, description="近 14 日回歸速度 (kg/週)；減重為正、增重為負")
    rate_28d_kg_per_week: ApiDecimal | None = Field(None, description="近 28 日回歸速度 (kg/週)；減重為正、增重為負")
    rate_pct_per_week: ApiDecimal | None = Field(None, description="28 日速度佔趨勢體重 %/週；減重為正")
    rate_class: WeightRateClass | None = Field(None, description="依 rate_pct_per_week 分類")
    is_plateau: bool = Field(..., description="今日 7 日平均 ≥ 21 天前 7 日平均 − 0.2 kg；資料不足 21 天一律 false")


class WeightTrendGoal(AutoSchema):
    """目標預估；reason 非 null 時不給日期。"""

    target: ApiDecimal = Field(..., description="目標體重 (kg)")
    remaining_kg: ApiDecimal | None = Field(None, description="趨勢體重 − 目標；正為待減、負為待增")
    eta_earliest: date | None = Field(None, description="以速度 +20% 估算的最早達標日")
    eta_latest: date | None = Field(None, description="以速度 −20% 估算的最晚達標日")
    reason: GoalEtaReason | None = Field(None, description="無法預估的原因")


class WeightTrendResponse(AutoSchema):
    """體重趨勢分析回應。"""

    daily: list[WeightTrendDaily]
    weekly: list[WeightTrendWeekly]
    current: WeightTrendCurrent
    goal: WeightTrendGoal | None = Field(None, description="無目標體重時為 null")
