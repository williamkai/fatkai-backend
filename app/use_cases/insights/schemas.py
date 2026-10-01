"""
綜合分析（熱量平衡 / 體重推估）— 跨模組聚合 DTO。

檔案結構：
- 上半：API-only StrEnum（不進 DB，僅綜合分析 endpoint）
- 下半：AutoSchema DTO（查詢參數與回應結構）
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import KCAL_PER_KG_FAT, BodyGoalType
from app.shared.numeric import ApiDecimal

# ──────────────────────────────────────────────
#  API Enum（不進 DB，僅綜合分析 endpoint）
# ──────────────────────────────────────────────


class ConsumedSource(StrEnum):
    """飲食攝取來源：實際紀錄或缺日平均補值。"""

    RECORDED = "recorded"
    IMPUTED = "imputed"


class InsightsGoalStatus(StrEnum):
    """目標體重進度（goal_progress 區塊存在時）。"""

    IN_PROGRESS = "in_progress"
    REACHED = "reached"


class InsightsCalibrationConfidence(StrEnum):
    """TDEE 校正可信度（依實測區間 recorded 天數與覆蓋率判定）。"""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class InsightsTdeeCalibrationCode(StrEnum):
    """TDEE 校正結論代碼（calibration_note_code 欄位使用）。"""

    LOW_CONFIDENCE = "TDEE_CALIBRATION_LOW_CONFIDENCE"
    UNAVAILABLE = "TDEE_CALIBRATION_UNAVAILABLE"
    ALIGNED = "TDEE_ALIGNED_WITH_FORMULA"
    HIGHER_THAN_FORMULA = "TDEE_HIGHER_THAN_FORMULA"
    LOWER_THAN_FORMULA = "TDEE_LOWER_THAN_FORMULA"


class InsightsVerdictStatus(StrEnum):
    """區間總評狀態（依目標類型與區間平均熱量差判定；資料不足時無法評分）。"""

    ON_TRACK = "on_track"  # 符合目標方向（減脂有赤字、增重有盈餘、維持接近平衡）
    MIXED = "mixed"  # 灰區：未明顯達標也未明顯偏離（如減脂但赤字不足）
    OFF_TRACK = "off_track"  # 明顯偏離目標（如減脂卻平均熱量盈餘過大）
    INSUFFICIENT_DATA = "insufficient_data"  # 資料不足無法判定（缺體態或無法計算熱量）


class InsightsVerdictCode(StrEnum):
    """區間總評細因代碼（供前端文案對照；與 status 搭配使用）。"""

    CUT_DEFICIT_OK = "CUT_DEFICIT_OK"  # 減脂：符合或低於飲食計畫目標
    CUT_SURPLUS = "CUT_SURPLUS"  # 減脂：平均熱量差明顯盈餘（高於目標）
    CUT_NEAR_MAINTENANCE = "CUT_NEAR_MAINTENANCE"  # 減脂：灰區，赤字不足但未嚴重盈餘
    BULK_SURPLUS_OK = "BULK_SURPLUS_OK"  # 增重：符合或高於飲食計畫目標
    BULK_DEFICIT = "BULK_DEFICIT"  # 增重：平均熱量差明顯赤字
    BULK_NEAR_MAINTENANCE = "BULK_NEAR_MAINTENANCE"  # 增重：灰區，盈餘不足但未嚴重赤字
    MAINTAIN_BALANCED = "MAINTAIN_BALANCED"  # 維持：平均熱量差接近平衡
    MAINTAIN_DRIFT = "MAINTAIN_DRIFT"  # 維持：灰區，熱量差漂移
    INSUFFICIENT_BODY_METRIC = "INSUFFICIENT_BODY_METRIC"  # 無體態紀錄，無法評分
    INSUFFICIENT_ENERGY = "INSUFFICIENT_ENERGY"  # 無法計算熱量平衡
    TDEE_HIGHER_THAN_FORMULA = "TDEE_HIGHER_THAN_FORMULA"  # 覆寫 code：反推 TDEE 高於公式 TDEE
    TDEE_LOWER_THAN_FORMULA = "TDEE_LOWER_THAN_FORMULA"  # 覆寫 code：反推 TDEE 低於公式


# ──────────────────────────────────────────────
#  Schemas
# ──────────────────────────────────────────────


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


class InsightsTdeeCalibration(AutoSchema):
    """個人化 TDEE 校正（早晨量測半開區間；攝取含 imputed，confidence 仍看 recorded 覆蓋）。"""

    formula_tdee_per_day: ApiDecimal = Field(
        ...,
        description=(
            "半開實測區間 [first_body, last_body) 內 LOCF 公式 TDEE 日均 (kcal)，不含熱量目標 offset；"
            "= total_target_kcal / measured_span_days − offset_per_day（無 offset 資訊時為目標日均）"
        ),
    )
    actual_tdee_per_day: ApiDecimal | None = Field(
        None,
        description=(
            "由實測 Δweight 與半開區間 adjusted 攝取（recorded + imputed）反推的日均消耗 (kcal)；"
            "= (total_consumed − Δkg × 7700) / measured_span_days"
        ),
    )
    tdee_delta_per_day: ApiDecimal | None = Field(
        None,
        description="actual - formula_tdee_per_day (kcal/日)；正值表示反推代謝高於公式 TDEE",
    )
    calibrated_target_kcal: ApiDecimal | None = Field(
        None,
        description=(
            "建議每日目標 (kcal)= actual_tdee + 保留的 calorie_offset；未套用 BMR 下限，"
            "請與 locf_bmr_kcal 一併由前端決定顯示"
        ),
    )
    locf_bmr_kcal: ApiDecimal | None = Field(
        None,
        description="實測區間迄日（last_body）LOCF 體態快照 BMR (kcal)；供前端 clamp 建議目標下限",
    )
    confidence: InsightsCalibrationConfidence = Field(
        ...,
        description=(
            "校正可信度：依半開區間 recorded 天數與覆蓋率 recorded_days / measured_span_days（high / medium / low）"
        ),
    )
    calibration_note_code: InsightsTdeeCalibrationCode = Field(
        ...,
        description="機器可讀文案 key",
        examples=["TDEE_HIGHER_THAN_FORMULA", "TDEE_ALIGNED_WITH_FORMULA"],
    )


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
    avg_consumed_kcal: ApiDecimal | None = Field(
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
    goal_type: BodyGoalType = Field(..., description="使用者飲食目標（來自 profile）")


class InsightsWeightSummary(AutoSchema):
    """體重：實測段落變化 + 錨定推估至 effective_end 的體重。"""

    first_body_date: date = Field(..., description="有效區間內第一筆體態紀錄日")
    last_body_date: date = Field(..., description="有效區間內最後一筆體態紀錄日")
    start_weight_kg: ApiDecimal = Field(..., description="first_body 當日體重 (kg)")
    last_measured_weight_kg: ApiDecimal = Field(..., description="last_body 當日體重 (kg)")
    measured_change_kg: ApiDecimal = Field(
        ...,
        description="last_measured - start_weight，僅實測體態點之間",
    )
    projected_weight_kg: ApiDecimal | None = Field(
        None,
        description=(
            "錨定推估至 effective_end 的體重 (kg)：last_measured + 延伸區熱量差 / 7700；無延伸區等同 last_measured。"
            "延伸區有任何一天沒有可用攝取資料（無實記也無法平均補值）時為 null：未知攝取不可當成零熱量差"
        ),
    )
    projected_change_kg: ApiDecimal | None = Field(
        None,
        description="projected_weight_kg - start_weight_kg（實測變化 + 延伸區熱量推估）；無投影時同為 null",
    )
    measured_span_days: int = Field(
        ...,
        ge=0,
        description=(
            "first_body 至 last_body 間隔曆日數 (last−first).days；"
            "TDEE 校正假設早晨量測，亦為半開加總 [first, last) 的日均分母"
        ),
    )
    full_span_days: int = Field(..., ge=0, description="first_body 至 effective_end 間隔曆日數")


class InsightsEnergyTrack(AutoSchema):
    """單一累積軌道：僅實記飲食日 (recorded) 或含缺日補值 (adjusted)。"""

    days_included: int = Field(..., ge=0, description="納入加總的曆日數")
    total_consumed_kcal: ApiDecimal = Field(..., description="累積攝取 (kcal)")
    total_target_kcal: ApiDecimal = Field(
        ...,
        description="累積飲食計畫目標熱量 (kcal)，LOCF target_calories ?? tdee",
    )
    total_balance_kcal: ApiDecimal = Field(
        ...,
        description="相對計畫目標的累積熱量差 (kcal)，consumed - target；負值代表低於計畫",
    )
    avg_balance_per_day: ApiDecimal = Field(
        ...,
        description="相對計畫目標的日均熱量差 (kcal)，total_balance / days_included",
    )
    total_maintenance_kcal: ApiDecimal = Field(
        ...,
        description="累積維持體重熱量 (kcal)，Σ daily.formula_tdee_kcal（有值日）",
    )
    total_balance_vs_maintenance_kcal: ApiDecimal = Field(
        ...,
        description="相對維持熱量的累積熱量差 (kcal)，Σ (consumed - formula_tdee)",
    )
    avg_balance_vs_maintenance_per_day: ApiDecimal = Field(
        ...,
        description="相對維持熱量的日均熱量差 (kcal)，total_balance_vs_maintenance / days_included",
    )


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
    estimated_change_kg: ApiDecimal = Field(
        ...,
        description="total_balance_vs_maintenance_kcal / kcal_per_kg；低於維持熱量為負（體重減少）",
    )
    delta_kg: ApiDecimal | None = Field(
        None,
        description="projected_change_kg - estimated_change_kg；實測+延伸推估 vs 全區間熱量理論差距",
    )


class InsightsReference(AutoSchema):
    """理論體重（熱量推估）雙軌，與 profile 目標體重無關。"""

    recorded: InsightsReferenceTrack | None = Field(None, description="對應 energy.recorded")
    adjusted: InsightsReferenceTrack | None = Field(None, description="對應 energy.adjusted")


class InsightsVerdict(AutoSchema):
    """區間總評；文案由前端依 status / code 對應。"""

    status: InsightsVerdictStatus = Field(..., description="總評狀態")
    code: InsightsVerdictCode = Field(..., description="機器可讀細因代碼，供前端文案對照")


class InsightsDailyPoint(AutoSchema):
    """有效區間內單一曆日（圖表與明細表）。"""

    target_date: date = Field(..., description="曆日（與飲食分析 target_date 一致）")
    consumed_kcal: ApiDecimal | None = Field(None, description="當日攝取 (kcal)，實記或平均補值")
    consumed_source: ConsumedSource | None = Field(
        None,
        description="攝取來源；無法計算當日平衡時可為 null",
    )
    target_kcal: ApiDecimal | None = Field(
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
    balance_kcal: ApiDecimal | None = Field(
        None,
        description="consumed - target (kcal)，計畫遵從用；不用於體重推估；無 target 時為 null",
    )
    weight_kg: ApiDecimal | None = Field(None, description="當日體態實測體重 (kg)，無紀錄則 null")
    projected_weight_kg: ApiDecimal | None = Field(
        None,
        description="圖表推估軌 (kg)：last_body 前為 start+全區間熱量差/7700；之後為 last_measured+延伸區/7700",
    )
    formula_tdee_kcal: ApiDecimal | None = Field(
        None,
        description="當日 LOCF 體態快照的公式 TDEE (kcal)，不含 calorie_offset",
    )
    bmr_kcal: ApiDecimal | None = Field(
        None,
        description="當日 LOCF 體態快照 BMR (kcal)；圖表維持帶下緣",
    )
    calibrated_target_kcal: ApiDecimal | None = Field(
        None,
        description="校正後建議每日目標 (kcal)；僅 tdee_calibration.confidence 非 low 時填入",
    )


class InsightsGoalProjectionPoint(AutoSchema):
    """目標達標圖表用：effective_end 之後的推估體重延伸點。"""

    target_date: date = Field(..., description="曆日")
    projected_weight_kg: ApiDecimal = Field(..., description="線性外插推估體重 (kg)，已 clamp 至目標方向")


class InsightsGoalProgress(AutoSchema):
    """目標體重進度（profile.target_weight_kg 有值且可算體重時才有此區塊）。"""

    goal_status: InsightsGoalStatus = Field(..., description="進行中或已達標")
    target_weight_kg: ApiDecimal = Field(..., description="profile 目標體重 (kg)")
    start_weight_kg: ApiDecimal = Field(..., description="有效區間第一筆體態體重 (kg)")
    last_measured_weight_kg: ApiDecimal = Field(..., description="最後一筆體態實測體重 (kg)")
    projected_weight_kg: ApiDecimal = Field(..., description="錨定推估至 effective_end 的體重 (kg)")
    remaining_kg: ApiDecimal = Field(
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
        description=(
            "預估達標週數：remaining / 朝向目標的有效週變化率。"
            "cut 需 rate<0；bulk 需 rate>0；maintain 依偏高/偏低與 rate 符號。"
            "已達標、速率為 0 或方向不符時為 null"
        ),
    )
    eta_weeks_from_energy: float | None = Field(
        None,
        description=("同上，但使用 rate_from_energy_kg_per_week；已達標、速率為 0 或方向不符時為 null"),
    )
    eta_date_from_weight: date | None = Field(
        None,
        description="依精確duration自effective_end向上取第一個可達曆日；無ETA時為null",
    )
    eta_date_from_energy: date | None = Field(
        None,
        description="同上，但使用未四捨五入的energy rate duration；無ETA時為null",
    )
    projection_extension: list[InsightsGoalProjectionPoint] = Field(
        default_factory=list,
        description="effective_end 之後至 ETA（上限 180 日）的推估體重點，供體重圖虛線延伸；已達標時為空",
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
    tdee_calibration: InsightsTdeeCalibration | None = Field(
        None,
        description="個人化 TDEE 校正；無法比較體重或 recorded 資料不足時為 null",
    )

    verdict: InsightsVerdict = Field(..., description="區間總評")
    daily: list[InsightsDailyPoint] = Field(
        default_factory=list,
        description="有效區間內逐日資料（含無紀錄日，供圖表連續軸）",
    )
