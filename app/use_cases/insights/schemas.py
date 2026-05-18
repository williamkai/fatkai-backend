"""綜合分析（熱量平衡 / 體重推估）— 跨模組聚合 DTO。

⚠️ Schema 異動時請同步前端 analytics types 與 OpenAPI 文件。
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import KCAL_PER_KG_FAT, GoalType


class ConsumedSource(StrEnum):
    """飲食攝取來源：實際紀錄或缺日平均補值。"""

    RECORDED = "recorded"
    IMPUTED = "imputed"


class InsightsGoalStatus(StrEnum):
    """目標體重進度（goal_progress 區塊存在時）。"""

    IN_PROGRESS = "in_progress"
    REACHED = "reached"


class InsightsVerdictStatus(StrEnum):
    """區間總評狀態。"""

    ON_TRACK = "on_track"
    MIXED = "mixed"
    OFF_TRACK = "off_track"
    INSUFFICIENT_DATA = "insufficient_data"


class EnergyBalanceInsightsParams(AutoSchema):
    """[查詢參數] 綜合分析區間（曆日，與飲食分析一致）。"""

    start_date: date = Field(..., title="起始日期", description="YYYY-MM-DD（含）")
    end_date: date = Field(..., title="結束日期", description="YYYY-MM-DD（含），通常為今日")

    @model_validator(mode="after")
    def validate_date_range(self) -> EnergyBalanceInsightsParams:
        if self.end_date < self.start_date:
            raise ValueError("end_date 不可早於 start_date")
        span_days = (self.end_date - self.start_date).days + 1
        if span_days > 365:
            raise ValueError("查詢區間不可超過 365 個曆日")
        return self


class InsightsMeta(AutoSchema):
    """查詢與有效分析區間、資料覆蓋率、能否計算各區塊。"""

    query_start_date: date = Field(..., description="使用者請求的起始曆日")
    query_end_date: date = Field(..., description="使用者請求的結束曆日")
    effective_start_date: date = Field(
        ...,
        description="實際納入計算的起日（max(query_start, 第一筆體態日)）",
    )
    effective_end_date: date = Field(
        ...,
        description="實際納入計算的迄日（= query_end，含最後體態之後的推估區間）",
    )
    effective_calendar_days: int = Field(..., ge=0, description="有效區間曆日數（含首尾）")
    diet_recorded_days: int = Field(..., ge=0, description="有效區間內有飲食紀錄的曆日數")
    diet_imputed_days: int = Field(..., ge=0, description="有效區間內以平均攝取補值的曆日數")
    diet_coverage_ratio: float | None = Field(
        None,
        description="diet_recorded_days / effective_calendar_days；有效區間為 0 時為 null",
    )
    body_record_count: int = Field(..., ge=0, description="有效查詢區間內體態紀錄筆數")
    last_body_record_date: date | None = Field(
        None,
        description="區間內最後一筆體態紀錄日；此日之後目標熱量沿用該快照（推估區間）",
    )
    days_after_last_body: int = Field(
        ...,
        ge=0,
        description="effective_end 晚於 last_body 的天數（推估區間曆日數，無 last_body 時為 0）",
    )
    avg_consumed_kcal: float | None = Field(
        None,
        description="有效區間內「有飲食紀錄日」的平均攝取 (kcal)，用於缺日補值；無紀錄日時為 null",
    )
    can_compute_energy: bool = Field(
        ...,
        description="是否可計算熱量平衡（需可 LOCF 目標熱量，通常需完整 profile + 體態快照）",
    )
    can_compare_weight: bool = Field(
        ...,
        description="是否可比較實測體重變化（至少 2 筆體態紀錄）",
    )
    goal_type: GoalType = Field(..., description="使用者飲食目標（來自 profile）")


class InsightsWeightSummary(AutoSchema):
    """體重：實測段落變化 + 推估至 effective_end 的目前體重。"""

    first_body_date: date = Field(..., description="有效區間內第一筆體態紀錄日")
    last_body_date: date = Field(..., description="有效區間內最後一筆體態紀錄日")
    start_weight_kg: float = Field(..., description="first_body 當日體重 (kg)")
    last_measured_weight_kg: float = Field(..., description="last_body 當日體重 (kg)")
    measured_change_kg: float = Field(
        ...,
        description="last_measured - start_weight，僅實測體態點之間",
    )
    projected_weight_kg: float = Field(
        ...,
        description="推估至 effective_end 的體重 (kg)，含最後體態後依熱量差累積換算",
    )
    projected_change_kg: float = Field(
        ...,
        description="projected_weight_kg - start_weight_kg",
    )
    measured_span_days: int = Field(..., ge=0, description="first_body 至 last_body 間隔曆日數")
    full_span_days: int = Field(..., ge=0, description="first_body 至 effective_end 間隔曆日數")


class InsightsEnergyTrack(AutoSchema):
    """單一累積軌道：僅實記飲食日 (recorded) 或含缺日補值 (adjusted)。"""

    days_included: int = Field(..., ge=0, description="納入加總的曆日數")
    total_consumed_kcal: float = Field(..., description="累積攝取 (kcal)")
    total_target_kcal: float = Field(..., description="累積目標熱量 (kcal)")
    total_balance_kcal: float = Field(
        ...,
        description="累積熱量差 (kcal)，consumed - target；負值代表赤字",
    )
    avg_balance_per_day: float = Field(..., description="total_balance / days_included")


class InsightsEnergySummary(AutoSchema):
    """熱量平衡雙軌：保守（僅有飲食紀錄日）與完整（含平均補值）。"""

    recorded: InsightsEnergyTrack | None = Field(
        None,
        description="僅加總 consumed_source=recorded 且可算 balance 的日子",
    )
    adjusted: InsightsEnergyTrack | None = Field(
        None,
        description="有效區間內所有可算 target 的曆日（缺飲食日以平均補值）",
    )


class InsightsReferenceTrack(AutoSchema):
    """由累積熱量差換算之理論體重變化，並與實測/推估體重對照。"""

    kcal_per_kg: float = Field(
        default=KCAL_PER_KG_FAT,
        description="換算常數 (kcal/kg)，預設 7700，供 UI 顯示公式",
    )
    estimated_change_kg: float = Field(
        ...,
        description="-total_balance_kcal / kcal_per_kg，負平衡對應體重減少",
    )
    delta_kg: float | None = Field(
        None,
        description="projected_change_kg - estimated_change_kg；資料不足時為 null",
    )


class InsightsReference(AutoSchema):
    """理論體重（熱量推估）雙軌，與 profile 目標體重無關。"""

    recorded: InsightsReferenceTrack | None = Field(None, description="對應 energy.recorded")
    adjusted: InsightsReferenceTrack | None = Field(None, description="對應 energy.adjusted")


class InsightsVerdict(AutoSchema):
    """區間總評；文案由前端依 status / code 對應。"""

    status: InsightsVerdictStatus = Field(..., description="總評狀態")
    code: str = Field(
        ...,
        description="機器可讀代碼，例如 CUT_DEFICIT_OK、INSUFFICIENT_BODY_METRIC",
        examples=["CUT_DEFICIT_OK", "INSUFFICIENT_BODY_METRIC"],
    )


class InsightsDailyPoint(AutoSchema):
    """有效區間內單一曆日（圖表與明細表）。"""

    target_date: date = Field(..., description="曆日（與飲食分析 target_date 一致）")
    consumed_kcal: float | None = Field(None, description="當日攝取 (kcal)，實記或平均補值")
    consumed_source: ConsumedSource | None = Field(
        None,
        description="攝取來源；無法計算當日平衡時可為 null",
    )
    target_kcal: float | None = Field(
        None,
        description="當日目標熱量 (kcal)，體態 LOCF：target_calories ?? tdee",
    )
    target_body_record_date: date | None = Field(
        None,
        description="目標熱量所依據的體態紀錄日（LOCF 快照來源）",
    )
    is_after_last_body: bool = Field(
        ...,
        description="是否落在 last_body_record_date 之後（推估延續區間）",
    )
    balance_kcal: float | None = Field(
        None,
        description="consumed - target (kcal)；無 target 時為 null",
    )
    weight_kg: float | None = Field(None, description="當日體態實測體重 (kg)，無紀錄則 null")
    projected_weight_kg: float | None = Field(
        None,
        description="累積推估體重軌 (kg)，供圖表虛線；無法推算時為 null",
    )


class InsightsGoalProgress(AutoSchema):
    """目標體重進度（profile.target_weight_kg 有值且可算體重時才有此區塊）。"""

    goal_status: InsightsGoalStatus = Field(..., description="進行中或已達標")
    target_weight_kg: float = Field(..., description="profile 目標體重 (kg)")
    start_weight_kg: float = Field(..., description="有效區間第一筆體態體重 (kg)")
    last_measured_weight_kg: float = Field(..., description="最後一筆體態實測體重 (kg)")
    projected_weight_kg: float = Field(..., description="推估至 effective_end 的體重 (kg)")
    remaining_kg: float = Field(
        ...,
        description="離目標差距 (kg)；方向依 goal_type 定義",
    )
    progress_ratio: float | None = Field(
        None,
        description="進度比例，例如 (start - projected) / (start - target)；無法定義時為 null",
    )
    rate_from_weight_kg_per_week: float | None = Field(
        None,
        description="依實測體重區間 (first→last) 的週變化率 (kg/週)",
    )
    rate_from_energy_kg_per_week: float | None = Field(
        None,
        description="依 projected_change 全區間的週變化率 (kg/週)",
    )
    eta_weeks_from_weight: float | None = Field(
        None,
        description="remaining / rate_from_weight；已達標或速率無效時為 null",
    )
    eta_weeks_from_energy: float | None = Field(
        None,
        description="remaining / rate_from_energy；已達標或速率無效時為 null",
    )
    eta_date_from_weight: date | None = Field(
        None,
        description="effective_end + eta_weeks_from_weight×7 日；無 ETA 時為 null",
    )
    eta_date_from_energy: date | None = Field(
        None,
        description="effective_end + eta_weeks_from_energy×7 日；無 ETA 時為 null",
    )


class EnergyBalanceInsightsResponse(AutoSchema):
    """[綜合分析] 熱量平衡與體重推估完整回應。"""

    meta: InsightsMeta = Field(..., description="區間、覆蓋率、旗標")
    weight: InsightsWeightSummary | None = Field(
        None,
        description="體重摘要；體態資料不足時為 null",
    )
    energy: InsightsEnergySummary | None = Field(
        None,
        description="熱量平衡雙軌；無法計算目標熱量時為 null",
    )
    reference: InsightsReference | None = Field(
        None,
        description="理論體重變化（7700 換算）；無 energy 時通常為 null",
    )
    goal_progress: InsightsGoalProgress | None = Field(
        None,
        description="目標體重與 ETA；未設定 target_weight_kg 時為 null",
    )
    verdict: InsightsVerdict = Field(..., description="區間總評")
    daily: list[InsightsDailyPoint] = Field(
        default_factory=list,
        description="有效區間內逐日資料（含無紀錄日，供圖表連續軸）",
    )
