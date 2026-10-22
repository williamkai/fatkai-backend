"""綜合分析：熱量平衡與體重推估（跨 nutrition / health / user）。

資料流（由 execute 串起）::

    body_in_query（區間內體態）→ 有效區間、實測體重、weight 摘要、推估起點
    body_for_locf（迄日前全部體態）→ LOCF → 每日 target_kcal
    飲食日加總 → 每日 consumed
    合併 → daily[] → energy / weight / reference / verdict / goal_progress

名詞對照
--------
LOCF（Last Observation Carried Forward，最後一筆沿用）
    體態不是每天都有紀錄；某天若沒有新體態，目標熱量沿用「該日及以前最近一筆」
    體態快照裡的 target_calories 或 tdee。見 `_build_locf_series`。

body_in_query
    查詢起日～迄日「區間內」的體態 list。用於：有效起日、實測體重點、weight 摘要、
    推估曲線的起點體重（區間內第一筆）。

body_for_locf
  查詢迄日（含）以前「全部」體態 list。僅餵給 `_build_locf_series`，不直接出現在 API。

recorded / adjusted（熱量雙軌）
    recorded：只加總有真實飲食紀錄的日子（保守）。
    adjusted：含缺日補值（imputed，用有紀錄日的平均攝取填補）。

balance_kcal
    當日攝取 − 當日計畫目標（kcal）。正＝吃得比計畫多；負＝吃得比計畫少。
    僅供遵從度、verdict 與 energy.total_balance_kcal，不用於體重推估。

projected_weight_kg（摘要）
    錨定推估：last_measured + 延伸區 Σ(consumed - formula_tdee) / 7700；
    無延伸區（effective_end = last_body）時等同 last_measured_weight_kg。
    延伸區有任何一天沒有可用攝取（無實記也無法平均補值）時為 null，goal_progress 也不輸出（L-072）。

projected_weight_kg（daily 圖表）
    last_body 以前：start + 全區間累積 / 7700（能量理論軌，與實測對照）。
    last_body 之後：last_measured + 延伸區累積 / 7700（與摘要一致）；當日沒有可用攝取時為 null。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import NamedTuple

from app.features.health.models import BodyMetricLog
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.utils import calorie_target_from_snapshot
from app.features.nutrition.repositories import DietDailySummaryRow, DietLogRepository
from app.features.user.models import UserProfile
from app.features.user.repositories import UserRepository
from app.shared.constants import KCAL_PER_KG_FAT, BodyGoalType
from app.shared.numeric import decimal_round, to_decimal
from app.use_cases.insights.schemas import (
    ConsumedSource,
    EnergyBalanceInsightsParams,
    EnergyBalanceInsightsResponse,
    InsightsCalibrationConfidence,
    InsightsDailyPoint,
    InsightsEnergySummary,
    InsightsEnergyTrack,
    InsightsGoalProgress,
    InsightsGoalProjectionPoint,
    InsightsGoalStatus,
    InsightsMeta,
    InsightsReference,
    InsightsReferenceTrack,
    InsightsTdeeCalibration,
    InsightsTdeeCalibrationCode,
    InsightsVerdict,
    InsightsVerdictCode,
    InsightsVerdictStatus,
    InsightsWeightSummary,
)

TDEE_CALIBRATION_DELTA_THRESHOLD = Decimal("200")
GOAL_PROJECTION_MAX_CALENDAR_DAYS = 180


@dataclass(frozen=True, slots=True)
class _MeasuredSpanTotals:
    """實測體重半開區間 [first_body, last_body) 內的加總，供 TDEE 校正（假設早晨量測）。"""

    total_consumed_kcal: Decimal
    total_target_kcal: Decimal
    recorded_days: int
    offset_per_day: Decimal | None


@dataclass(frozen=True, slots=True)
class _EffectiveWindow:
    """有效分析時間窗（內部用，多處函數共用）。

    對應 API 主要落在 `meta` 與能否產出 `weight` / `energy`。
    """

    query_start: date  # 使用者請求的起日
    query_end: date  # 使用者請求的迄日
    effective_start: date  # 實際納入計算的起日 = max(查詢起日, 區間內第一筆體態日)
    effective_end: date  # 實際納入計算的迄日（通常 = query_end）
    effective_calendar_days: int  # 有效區間曆日數（含首尾）
    body_logs_in_query: list[BodyMetricLog]  # 區間內體態（= body_in_query）
    first_body_date: date | None  # 區間內第一筆體態日
    last_body_date: date | None  # 區間內最後一筆體態日
    days_after_last_body: int  # 最後體態日之後到 effective_end 的天數（推估延續區）
    can_compare_weight: bool  # 區間內 ≥2 筆體態才可算實測體重變化
    can_compute_energy: bool  # 有效區間每天都要有非 null 的 LOCF target_kcal


@dataclass(frozen=True, slots=True)
class _TargetSnapshot:
    """單一曆日的目標熱量快照（LOCF 結果，內部用）。"""

    target_kcal: Decimal | None  # 當日目標攝取；來自體態 target_calories ?? tdee
    formula_tdee_kcal: Decimal | None  # 當日 LOCF 快照 raw tdee（不含 offset）
    target_body_record_date: date | None  # 目標熱量沿用哪一天的體態紀錄
    bmr_kcal: Decimal | None = None  # 當日 LOCF 快照 BMR (kcal)


@dataclass(frozen=True, slots=True)
class _ConsumedMaps:
    """飲食攝取彙總（內部用）。"""

    consumed_by_date: dict[date, Decimal]  # 有飲食紀錄日的總攝取 kcal
    avg_consumed_kcal: Decimal | None  # 有紀錄日的平均攝取（供 imputed 補值）
    diet_recorded_days: int  # 有飲食紀錄的曆日數
    diet_imputed_days: int  # 以平均補值的曆日數（由 execute 從 daily 計數後填入）


@dataclass(frozen=True, slots=True)
class _DailySeriesResult:
    """`_load_daily_series` 的輸出：逐日資料與摘要階段需要的中介狀態（內部用）。"""

    daily: list[InsightsDailyPoint]
    window: _EffectiveWindow
    consumed_maps: _ConsumedMaps
    locf: dict[date, _TargetSnapshot]
    profile: UserProfile | None
    goal_type: BodyGoalType


@dataclass(frozen=True, slots=True)
class _SummaryResult:
    """`_summarize_daily_series` 的輸出：組裝最終回應所需的所有摘要區塊。"""

    daily: list[InsightsDailyPoint]
    meta: InsightsMeta
    weight: InsightsWeightSummary | None
    energy: InsightsEnergySummary | None
    reference: InsightsReference | None
    goal_progress: InsightsGoalProgress | None
    tdee_calibration: InsightsTdeeCalibration | None
    verdict: InsightsVerdict


class GetEnergyBalanceInsightsUseCase:
    """熱量平衡綜合分析 Use Case。

    用途：
        協調 User / DietLog / BodyMetric 三個 Repository，純計算、不寫入 DB。

    輸出：
        `EnergyBalanceInsightsResponse`（meta、daily、energy、weight、reference、
        goal_progress、verdict）。
    """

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
        """執行綜合分析（主流程）。

        輸入：user_id、查詢區間 start_date / end_date。
        輸出：完整 `EnergyBalanceInsightsResponse`。
        """
        series = await self._load_daily_series(user_id, params)
        summary = _summarize_daily_series(params, series)

        # 組裝 API 回應
        return EnergyBalanceInsightsResponse(
            meta=summary.meta,
            weight=summary.weight,
            energy=summary.energy,
            reference=summary.reference,
            goal_progress=summary.goal_progress,
            tdee_calibration=summary.tdee_calibration,
            verdict=summary.verdict,
            daily=summary.daily,
        )

    async def _load_daily_series(
        self,
        user_id: int,
        params: EnergyBalanceInsightsParams,
    ) -> _DailySeriesResult:
        """步驟 1～6：讀使用者／體態／飲食，展開 LOCF 與逐日資料（`daily[]`）。"""
        # 步驟 1：讀使用者與 profile（goal_type、target_weight_kg 等）
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        profile = user.profile
        goal_type = BodyGoalType(profile.goal_type) if profile else BodyGoalType.MAINTAIN

        # 步驟 2：查兩包體態（同一 AsyncSession 不可並行 gather）
        #   body_in_query → 步驟 3 window、步驟 6 daily 實測體重、步驟 8 weight 摘要
        #   body_for_locf  → 步驟 5 LOCF，只算每日 target_kcal
        body_in_query = await self.body_metric_repo.list_logs_in_range_asc(
            user_id=user_id,
            start_date=params.start_date,
            end_date=params.end_date,
        )
        body_for_locf = await self.body_metric_repo.list_logs_up_to_asc(user_id=user_id, end_date=params.end_date)

        # 步驟 3：決定有效分析區間（effective_start 等）→ meta、飲食查詢起日
        window = _resolve_effective_window(params.start_date, params.end_date, body_in_query)

        # 步驟 4：查有效區間內的飲食日加總（每天 total_calories）
        diet_rows = await self.diet_log_repo.get_daily_summary_rows(
            user_id=user_id,
            start_date=window.effective_start,
            end_date=params.end_date,
        )
        effective_days = _iter_calendar_days(window.effective_start, window.effective_end)
        # 步驟 5：LOCF 展開為每日目標熱量；檢查是否每天都能算能量
        locf = _build_locf_series(body_for_locf, effective_days)
        window = _apply_can_compute_energy(window, effective_days, locf)

        consumed_maps = _build_consumed_maps(diet_rows, window)
        # 步驟 6：組逐日資料（圖表主體 daily[]）
        daily = _build_daily_points(window, locf, consumed_maps, body_in_query)
        diet_imputed_days = sum(1 for p in daily if p.consumed_source == ConsumedSource.IMPUTED)
        consumed_maps = dataclasses.replace(consumed_maps, diet_imputed_days=diet_imputed_days)

        return _DailySeriesResult(
            daily=daily,
            window=window,
            consumed_maps=consumed_maps,
            locf=locf,
            profile=profile,
            goal_type=goal_type,
        )


def _iter_calendar_days(start: date, end: date) -> list[date]:
    """產生 [start, end] 每一個曆日（含首尾）。

    用途：逐日迴圈（daily、LOCF 檢查等）。
    輸出：date list；若 end < start 則回傳空 list。
    """
    if end < start:
        return []
    # 以偏移量產生，避免 end 為 date.max 時計算末日次日而 OverflowError（M-020）
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def _resolve_effective_window(
    query_start: date,
    query_end: date,
    body_logs_in_query: list[BodyMetricLog],
) -> _EffectiveWindow:
    """決定「實際從哪天開始算」與體態相關旗標。

    規則：
        effective_start = max(查詢起日, 區間內第一筆體態日)；若區間內無體態則 = 查詢起日。
        effective_end = 查詢迄日（含最後體態之後的推估延續）。

    輸入：查詢區間、body_in_query。
    輸出：`_EffectiveWindow`（此時 can_compute_energy 尚為 False）。

    影響 API：`meta.effective_*`、`meta.body_record_count`、`meta.can_compare_weight` 等。
    """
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
    """檢查有效區間「每一天」是否都有非 null 的 LOCF target_kcal。

    用途：決定能否計算熱量平衡；任一曆日無法取得目標熱量則 can_compute_energy=False。

    常見失敗原因：
        1. 區間內無體態（effective_start 早於任何 LOCF 快照）
        2. 體態快照缺 target_calories 與 tdee（LOCF 有 entry 但 target_kcal 為 None）
        3. 防禦性：body_for_locf 與 body_in_query 不一致導致 LOCF 缺口（理論上罕見）

    影響 API：`meta.can_compute_energy`；為 False 時 `energy`、`reference` 為 null。
    """
    if not effective_days:
        return window
    if window.first_body_date is None:
        return dataclasses.replace(window, can_compute_energy=False)
    can_compute = all((snap := locf.get(day)) is not None and snap.target_kcal is not None for day in effective_days)
    return dataclasses.replace(window, can_compute_energy=can_compute)


def _build_locf_series(
    body_logs_sorted: list[BodyMetricLog],
    days: list[date],
) -> dict[date, _TargetSnapshot]:
    """LOCF：為有效區間每個曆日填入目標熱量。

    演算法（升序掃體態）：
        對每個 day，沿用 record_date <= day 的最後一筆體態；
        target_kcal = 該筆的 target_calories，若無則用 tdee。

    例：僅 3/10 有一筆體態 → 3/10～3/31 每天 target 都來自 3/10 那筆。

    輸入：body_for_locf（迄日前全部體態）、effective_days。
    輸出：dict[date, _TargetSnapshot]。

    影響 API：`daily[].target_kcal`、`daily[].target_body_record_date`、推估體重與 energy。
    """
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
        target_kcal = calorie_target_from_snapshot(current.target_calories, current.tdee)
        result[day] = _TargetSnapshot(
            target_kcal=decimal_round(to_decimal(target_kcal), 1) if target_kcal is not None else None,
            formula_tdee_kcal=decimal_round(to_decimal(current.tdee), 2) if current.tdee is not None else None,
            target_body_record_date=current.record_date,
            bmr_kcal=decimal_round(to_decimal(current.bmr), 2) if current.bmr is not None else None,
        )
    return result


def _build_consumed_maps(
    diet_rows: list[DietDailySummaryRow],
    window: _EffectiveWindow,
) -> _ConsumedMaps:
    """把飲食 repo 的日加總列轉成「日期 → 總攝取」並算平均。

    輸入：get_daily_summary_rows 回傳列（含 target_date、total_calories）。
    輸出：`_ConsumedMaps`（diet_imputed_days 初值為 0，由 execute 從 daily 計數後更新）。

    影響 API：`meta.diet_recorded_days`、`meta.avg_consumed_kcal`、`meta.diet_coverage_ratio`。
    """
    consumed_by_date: dict[date, Decimal] = {}
    for row in diet_rows:
        if window.effective_start <= row.target_date <= window.effective_end:
            consumed_by_date[row.target_date] = row.total_calories

    recorded_values = list(consumed_by_date.values())
    avg_consumed = (
        decimal_round(sum(recorded_values, Decimal("0")) / len(recorded_values), 2) if recorded_values else None
    )

    return _ConsumedMaps(
        consumed_by_date=consumed_by_date,
        avg_consumed_kcal=avg_consumed,
        diet_recorded_days=len(consumed_by_date),
        diet_imputed_days=0,
    )


def _sum_balance_after_last_body(
    daily: list[InsightsDailyPoint],
    last_body_date: date,
) -> Decimal:
    """僅加總 day > last_body_date 的 (consumed - formula_tdee)。"""
    total = Decimal("0")
    for point in daily:
        if point.target_date <= last_body_date:
            continue
        if point.consumed_kcal is None or point.formula_tdee_kcal is None:
            continue
        total += point.consumed_kcal - point.formula_tdee_kcal
    return total


def _has_unknown_extension_intake(daily: list[InsightsDailyPoint], last_body_date: date) -> bool:
    """延伸區（day > last_body_date）是否有任何一天沒有可用攝取（consumed_kcal 為 None）。"""
    return any(point.target_date > last_body_date and point.consumed_kcal is None for point in daily)


def _projected_weight_from_balance(
    anchor_weight: Decimal,
    balance_kcal: Decimal,
) -> Decimal:
    """錨定體重 + 熱量差換算體重變化（7700 kcal/kg）。"""
    return decimal_round(
        anchor_weight + balance_kcal / to_decimal(KCAL_PER_KG_FAT),
        2,
    )


def _build_daily_points(
    window: _EffectiveWindow,
    locf: dict[date, _TargetSnapshot],
    consumed_maps: _ConsumedMaps,
    body_logs_in_query: list[BodyMetricLog],
) -> list[InsightsDailyPoint]:
    """組有效區間內「每一天」的綜合資料列（圖表核心）。

    合併來源：
        locf（body_for_locf）→ target_kcal
        consumed_maps（飲食）→ consumed_kcal；缺日且可補 → IMPUTED
        body_in_query → 當天 weight_kg、推估起點 start_weight

    公式：
        balance_kcal = consumed_kcal - target_kcal（計畫遵從，不參與體重推估）
        day <= last_body：projected = start + Σ(consumed - formula_tdee) / 7700
        day > last_body：projected = last_measured + Σ延伸區(consumed - formula_tdee) / 7700

    輸出：daily 列表（imputed 天數由呼叫端從 consumed_source 反推）。

    影響 API：`daily[]` 全部欄位；並驅動 energy、weight、reference。
    """
    body_by_date = {log.record_date: log for log in body_logs_in_query}
    start_weight: Decimal | None = to_decimal(body_logs_in_query[0].weight) if body_logs_in_query else None
    last_measured_weight: Decimal | None = to_decimal(body_logs_in_query[-1].weight) if body_logs_in_query else None
    ctx = _DayContext(
        consumed_maps=consumed_maps,
        body_by_date=body_by_date,
        window=window,
        last_body_date=window.last_body_date,
        start_weight=start_weight,
        last_measured_weight=last_measured_weight,
    )

    points: list[InsightsDailyPoint] = []
    cum_balance_vs_maintenance = Decimal("0")
    cum_balance_after_last_body = Decimal("0")

    for day in _iter_calendar_days(window.effective_start, window.effective_end):
        point, cum_balance_vs_maintenance, cum_balance_after_last_body = _compute_day_point(
            day=day,
            snap=locf.get(day),
            ctx=ctx,
            cum_balance_vs_maintenance=cum_balance_vs_maintenance,
            cum_balance_after_last_body=cum_balance_after_last_body,
        )
        points.append(point)

    return points


@dataclass(frozen=True, slots=True)
class _DayContext:
    """`_build_daily_points` 迴圈期間不變的每日運算輸入（內部用，避免逐日重複傳一長串參數）。"""

    consumed_maps: _ConsumedMaps
    body_by_date: dict[date, BodyMetricLog]
    window: _EffectiveWindow
    last_body_date: date | None
    start_weight: Decimal | None
    last_measured_weight: Decimal | None


def _resolve_day_consumed(
    day: date,
    snap: _TargetSnapshot | None,
    consumed_maps: _ConsumedMaps,
    target_kcal: Decimal | None,
) -> tuple[Decimal | None, ConsumedSource | None]:
    """決定當日 consumed_kcal 來源：有紀錄用紀錄；沒紀錄但可補值 → IMPUTED；否則 None。"""
    if day in consumed_maps.consumed_by_date:
        return consumed_maps.consumed_by_date[day], ConsumedSource.RECORDED
    if consumed_maps.avg_consumed_kcal is not None and target_kcal is not None:
        return consumed_maps.avg_consumed_kcal, ConsumedSource.IMPUTED
    return None, None


def _accumulate_day_balance(  # noqa: PLR0913
    day: date,
    consumed_kcal: Decimal | None,
    formula_tdee_kcal: Decimal | None,
    ctx: _DayContext,
    cum_balance_vs_maintenance: Decimal,
    cum_balance_after_last_body: Decimal,
) -> tuple[Decimal | None, Decimal, Decimal]:
    """更新累積熱量差，並算出當日 projected_weight_kg（體重推估曲線核心）。

    輸出：(projected_weight_kg, 更新後 cum_balance_vs_maintenance, 更新後 cum_balance_after_last_body)。
    """
    last_body_date = ctx.last_body_date
    if consumed_kcal is not None and formula_tdee_kcal is not None:
        day_balance_vs_maintenance = consumed_kcal - formula_tdee_kcal
        cum_balance_vs_maintenance += day_balance_vs_maintenance
        if last_body_date is not None and day > last_body_date:
            cum_balance_after_last_body += day_balance_vs_maintenance

    projected_weight_kg: Decimal | None = None
    if ctx.window.can_compute_energy:
        if last_body_date is not None and day > last_body_date and ctx.last_measured_weight is not None:
            # 延伸區該日沒有可用攝取（無實記也無法平均補值）：未知攝取不可當成零熱量差，不輸出投影（L-072）
            if consumed_kcal is not None:
                projected_weight_kg = _projected_weight_from_balance(
                    ctx.last_measured_weight, cum_balance_after_last_body
                )
        elif ctx.start_weight is not None:
            projected_weight_kg = _projected_weight_from_balance(ctx.start_weight, cum_balance_vs_maintenance)

    return projected_weight_kg, cum_balance_vs_maintenance, cum_balance_after_last_body


def _compute_day_point(
    *,
    day: date,
    snap: _TargetSnapshot | None,
    ctx: _DayContext,
    cum_balance_vs_maintenance: Decimal,
    cum_balance_after_last_body: Decimal,
) -> tuple[InsightsDailyPoint, Decimal, Decimal]:
    """算單一曆日的資料列（`_build_daily_points` 迴圈主體抽出）。

    輸出：(當日資料列, 更新後的 cum_balance_vs_maintenance, 更新後的 cum_balance_after_last_body)。
    兩個累積量由呼叫端逐日往下傳遞，供推估體重的錨定計算使用。
    """
    target_kcal = snap.target_kcal if snap else None
    target_body_date = snap.target_body_record_date if snap else None
    formula_tdee_kcal = snap.formula_tdee_kcal if snap else None
    bmr_kcal = snap.bmr_kcal if snap else None

    consumed_kcal, consumed_source = _resolve_day_consumed(day, snap, ctx.consumed_maps, target_kcal)

    balance_kcal: Decimal | None = None
    if consumed_kcal is not None and target_kcal is not None:
        balance_kcal = decimal_round(consumed_kcal - target_kcal, 2)

    projected_weight_kg, cum_balance_vs_maintenance, cum_balance_after_last_body = _accumulate_day_balance(
        day, consumed_kcal, formula_tdee_kcal, ctx, cum_balance_vs_maintenance, cum_balance_after_last_body
    )

    weight_kg = ctx.body_by_date[day].weight if day in ctx.body_by_date else None
    is_after_last_body = ctx.last_body_date is not None and day > ctx.last_body_date

    point = InsightsDailyPoint(
        target_date=day,
        consumed_kcal=consumed_kcal,
        consumed_source=consumed_source,
        target_kcal=target_kcal,
        target_body_record_date=target_body_date,
        is_after_last_body=is_after_last_body,
        balance_kcal=balance_kcal,
        weight_kg=weight_kg,
        projected_weight_kg=projected_weight_kg,
        formula_tdee_kcal=formula_tdee_kcal,
        bmr_kcal=bmr_kcal,
        calibrated_target_kcal=None,
    )
    return point, cum_balance_vs_maintenance, cum_balance_after_last_body


def _summarize_measured_span(
    daily: list[InsightsDailyPoint],
    weight: InsightsWeightSummary,
) -> _MeasuredSpanTotals | None:
    """加總早晨量測半開區間 [first_body, last_body) 的攝取、LOCF 目標與 calorie_offset。

    末日飲食發生於最後一次早晨秤重之後，不納入造成 Δweight 的能量加總。

    半開區間內任一曆日缺 target_kcal（LOCF 快照缺 target_calories 與 tdee）時直接回傳 None：
    缺值不是 0，若把它當 0 加總會讓 formula_tdee_per_day 失真，進而推出虛假的高信心校正結論。
    """
    total_consumed = Decimal("0")
    total_target = Decimal("0")
    recorded_days = 0
    offset_values: list[Decimal] = []

    for point in daily:
        if point.target_date < weight.first_body_date or point.target_date >= weight.last_body_date:
            continue
        if point.target_kcal is None:
            return None
        total_target += to_decimal(point.target_kcal)
        if point.formula_tdee_kcal is not None:
            offset_values.append(to_decimal(point.target_kcal) - to_decimal(point.formula_tdee_kcal))
        if point.consumed_kcal is not None and point.consumed_source in (
            ConsumedSource.RECORDED,
            ConsumedSource.IMPUTED,
        ):
            total_consumed += to_decimal(point.consumed_kcal)
        if point.consumed_source == ConsumedSource.RECORDED and point.consumed_kcal is not None:
            recorded_days += 1

    if recorded_days == 0:
        return None

    offset_per_day: Decimal | None = None
    if offset_values:
        offset_per_day = decimal_round(sum(offset_values, Decimal("0")) / len(offset_values), 2)

    return _MeasuredSpanTotals(
        total_consumed_kcal=total_consumed,
        total_target_kcal=total_target,
        recorded_days=recorded_days,
        offset_per_day=offset_per_day,
    )


def _calibration_confidence(recorded_days: int, measured_span_days: int) -> InsightsCalibrationConfidence:
    """依 recorded 天數與覆蓋率判定校正可信度。"""
    if measured_span_days <= 0:
        return InsightsCalibrationConfidence.LOW
    coverage = recorded_days / measured_span_days
    if recorded_days >= 14 and coverage >= 0.8:
        return InsightsCalibrationConfidence.HIGH
    if recorded_days >= 7 and coverage >= 0.5:
        return InsightsCalibrationConfidence.MEDIUM
    return InsightsCalibrationConfidence.LOW


def _calibration_note_code(
    confidence: InsightsCalibrationConfidence,
    tdee_delta: Decimal | None,
) -> InsightsTdeeCalibrationCode:
    if confidence == InsightsCalibrationConfidence.LOW:
        return InsightsTdeeCalibrationCode.LOW_CONFIDENCE
    if tdee_delta is None:
        return InsightsTdeeCalibrationCode.UNAVAILABLE
    if tdee_delta > TDEE_CALIBRATION_DELTA_THRESHOLD:
        return InsightsTdeeCalibrationCode.HIGHER_THAN_FORMULA
    if tdee_delta < -TDEE_CALIBRATION_DELTA_THRESHOLD:
        return InsightsTdeeCalibrationCode.LOWER_THAN_FORMULA
    return InsightsTdeeCalibrationCode.ALIGNED


def _build_tdee_calibration(
    *,
    window: _EffectiveWindow,
    weight: InsightsWeightSummary | None,
    daily: list[InsightsDailyPoint],
    locf: dict[date, _TargetSnapshot],
) -> InsightsTdeeCalibration | None:
    """由實測體重變化與半開區間 adjusted 攝取反推個人化 TDEE，並與目標日均比對。"""
    if not window.can_compare_weight or weight is None or weight.measured_span_days <= 0:
        return None

    span_totals = _summarize_measured_span(daily, weight)
    if span_totals is None:
        return None

    measured_span_days = weight.measured_span_days
    span_days_dec = Decimal(measured_span_days)
    # 與實際代謝比較的基準必須是「公式 TDEE」（不含熱量目標 offset）：目標日均 = 公式 TDEE + offset，
    # 若直接拿目標日均比，有熱量目標的使用者即使公式完全準確也會被誤判為高於／低於公式（S2、Q-B07-06）。
    # 缺少公式資訊（offset_per_day 為 None）時無法還原，退回目標日均。
    target_per_day = span_totals.total_target_kcal / span_days_dec
    formula_tdee_per_day = decimal_round(target_per_day - (span_totals.offset_per_day or Decimal("0")), 2)
    actual_expenditure = span_totals.total_consumed_kcal - (
        to_decimal(weight.measured_change_kg) * to_decimal(KCAL_PER_KG_FAT)
    )
    actual_tdee_per_day = decimal_round(actual_expenditure / span_days_dec, 2)
    tdee_delta = decimal_round(actual_tdee_per_day - formula_tdee_per_day, 2)

    confidence = _calibration_confidence(span_totals.recorded_days, measured_span_days)
    calibrated_target_kcal: Decimal | None = None
    if span_totals.offset_per_day is not None:
        calibrated_target_kcal = decimal_round(
            actual_tdee_per_day + span_totals.offset_per_day,
            2,
        )

    locf_bmr_kcal: Decimal | None = None
    last_snap = locf.get(weight.last_body_date)
    if last_snap is not None:
        locf_bmr_kcal = last_snap.bmr_kcal

    return InsightsTdeeCalibration(
        formula_tdee_per_day=formula_tdee_per_day,
        actual_tdee_per_day=actual_tdee_per_day,
        tdee_delta_per_day=tdee_delta,
        calibrated_target_kcal=calibrated_target_kcal,
        locf_bmr_kcal=locf_bmr_kcal,
        confidence=confidence,
        calibration_note_code=_calibration_note_code(confidence, tdee_delta),
    )


def _apply_calibrated_target_to_daily(
    daily: list[InsightsDailyPoint],
    calibrated_target_kcal: Decimal,
) -> list[InsightsDailyPoint]:
    """將校正後建議目標寫入逐日資料（供圖表參考線）。"""
    return [point.model_copy(update={"calibrated_target_kcal": calibrated_target_kcal}) for point in daily]


def _build_meta(
    params: EnergyBalanceInsightsParams,
    window: _EffectiveWindow,
    consumed_maps: _ConsumedMaps,
    goal_type: BodyGoalType,
) -> InsightsMeta:
    """組裝區間說明與資料品質旗標。

    影響 API：回應中的 `meta` 區塊（覆蓋率、能否算能量／比較體重等）。
    """
    coverage: float | None = None
    if window.effective_calendar_days > 0:
        # Decimal 四捨五入（ROUND_HALF_UP）；內建 round 為銀行家進位，與前端 roundHalfUp 在 .xxxx5 平手時會差 0.0001
        coverage = float(
            decimal_round(Decimal(consumed_maps.diet_recorded_days) / Decimal(window.effective_calendar_days), 4)
        )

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
    """熱量平衡區間摘要（雙軌：recorded 與 adjusted）。

    影響 API：`energy.recorded`、`energy.adjusted`。
    """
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
    """單一軌道：加總區間內的攝取、目標、熱量差。

    include_imputed=False：只算 consumed_source=recorded 的日子。
    include_imputed=True：含補值日（adjusted 軌，verdict 也用此軌平均）。

    影響 API：`energy.*` 各累計欄位；`verdict` 使用 adjusted.avg_balance_per_day。
    """
    total_consumed = Decimal("0")
    total_target = Decimal("0")
    total_balance = Decimal("0")
    total_maintenance = Decimal("0")
    total_balance_vs_maintenance = Decimal("0")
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
        if point.formula_tdee_kcal is not None:
            total_maintenance += point.formula_tdee_kcal
            total_balance_vs_maintenance += point.consumed_kcal - point.formula_tdee_kcal

    if days_included == 0:
        return None

    days_dec = Decimal(days_included)
    return InsightsEnergyTrack(
        days_included=days_included,
        total_consumed_kcal=decimal_round(total_consumed, 2),
        total_target_kcal=decimal_round(total_target, 2),
        total_balance_kcal=decimal_round(total_balance, 2),
        avg_balance_per_day=decimal_round(total_balance / days_dec, 2),
        total_maintenance_kcal=decimal_round(total_maintenance, 2),
        total_balance_vs_maintenance_kcal=decimal_round(total_balance_vs_maintenance, 2),
        avg_balance_vs_maintenance_per_day=decimal_round(total_balance_vs_maintenance / days_dec, 2),
    )


def _summarize_weight(
    window: _EffectiveWindow,
    daily: list[InsightsDailyPoint],
    body_logs_in_query: list[BodyMetricLog],
) -> InsightsWeightSummary | None:
    """體重摘要：實測變化 vs 錨定推估終點。

    需 can_compare_weight（區間內 ≥2 筆體態），否則回傳 None。

    實測：區間內第一筆～最後一筆體重。
    推估：無延伸區 = last_measured；有延伸區 = last_measured + 延伸熱量差 / 7700。

    影響 API：`weight` 區塊；並供 reference、goal_progress 使用。
    """
    if not window.can_compare_weight or not body_logs_in_query:
        return None

    first = body_logs_in_query[0]
    last = body_logs_in_query[-1]
    last_measured = to_decimal(last.weight)
    projected_weight: Decimal | None
    if window.days_after_last_body > 0:
        if _has_unknown_extension_intake(daily, last.record_date):
            projected_weight = None  # 延伸區有攝取未知的日子：不輸出數值投影（L-072）
        else:
            extension_balance = _sum_balance_after_last_body(daily, last.record_date)
            projected_weight = _projected_weight_from_balance(last_measured, extension_balance)
    else:
        projected_weight = last_measured

    measured_span_days = (last.record_date - first.record_date).days
    full_span_days = (window.effective_end - first.record_date).days

    return InsightsWeightSummary(
        first_body_date=first.record_date,
        last_body_date=last.record_date,
        start_weight_kg=to_decimal(first.weight),
        last_measured_weight_kg=to_decimal(last.weight),
        measured_change_kg=decimal_round(to_decimal(last.weight) - to_decimal(first.weight), 2),
        projected_weight_kg=None if projected_weight is None else to_decimal(projected_weight),
        projected_change_kg=(
            None
            if projected_weight is None
            else decimal_round(to_decimal(projected_weight) - to_decimal(first.weight), 2)
        ),
        measured_span_days=measured_span_days,
        full_span_days=full_span_days,
    )


def _summarize_reference(
    energy: InsightsEnergySummary,
    weight: InsightsWeightSummary | None,
) -> InsightsReference:
    """理論體重變化（7700 kcal/kg）與錨定推估體重變化對照。

    公式：
        estimated_change_kg = total_balance_vs_maintenance_kcal / 7700（全區間能量理論）
        delta_kg = projected_change_kg - estimated_change_kg（實測+延伸 vs 純熱量理論差距）

    影響 API：`reference.recorded`、`reference.adjusted`。
    """
    projected_change = weight.projected_change_kg if weight else None

    def track_from_energy(track: InsightsEnergyTrack | None) -> InsightsReferenceTrack | None:
        if track is None:
            return None
        estimated = decimal_round(
            track.total_balance_vs_maintenance_kcal / to_decimal(KCAL_PER_KG_FAT),
            2,
        )
        delta: Decimal | None = None
        if projected_change is not None:
            delta = decimal_round(to_decimal(projected_change) - estimated, 2)
        return InsightsReferenceTrack(
            estimated_change_kg=estimated,
            delta_kg=delta,
        )

    return InsightsReference(
        recorded=track_from_energy(energy.recorded),
        adjusted=track_from_energy(energy.adjusted),
    )


def _clamp_projected_toward_target(
    goal_type: BodyGoalType,
    target_weight_kg: Decimal,
    projected_kg: Decimal,
) -> Decimal:
    """推估延伸點不得穿越目標體重（cut 不低於目標、bulk 不高於目標）。"""
    if goal_type == BodyGoalType.CUT:
        return max(projected_kg, target_weight_kg)
    if goal_type == BodyGoalType.BULK:
        return min(projected_kg, target_weight_kg)
    return projected_kg


def _goal_projection_end_date(
    effective_end: date,
    eta_date_from_weight: date | None,
    eta_date_from_energy: date | None,
) -> date | None:
    """延伸推估的曆日上限：ETA 與 180 日 cap 中取最早且晚於 effective_end 者。"""
    if effective_end > date.max - timedelta(days=GOAL_PROJECTION_MAX_CALENDAR_DAYS):
        return None  # 已逼近 date.max，無可延伸的曆日（M-020）
    cap_end = effective_end + timedelta(days=GOAL_PROJECTION_MAX_CALENDAR_DAYS)
    candidates: list[date] = [cap_end]
    if eta_date_from_weight is not None:
        candidates.append(eta_date_from_weight)
    if eta_date_from_energy is not None:
        candidates.append(eta_date_from_energy)
    end_date = min(candidates)
    if end_date <= effective_end:
        return None
    return end_date


def _build_goal_projection_extension(  # noqa: PLR0913
    *,
    goal_type: BodyGoalType,
    target_weight_kg: Decimal | float,
    goal_status: InsightsGoalStatus,
    rate_energy_kg_per_week: Decimal | float | None,  # 允許接收 Decimal | float | None
    projected_weight_kg: Decimal | float,
    window: _EffectiveWindow,
    eta_date_from_weight: date | None,
    eta_date_from_energy: date | None,
) -> list[InsightsGoalProjectionPoint]:
    """effective_end 之後依熱量推估週變化率線性延伸，供體重圖虛線接續至達標區間。"""
    target_weight_kg = to_decimal(target_weight_kg)
    projected_weight_kg = to_decimal(projected_weight_kg)
    rate_energy = to_decimal(rate_energy_kg_per_week) if rate_energy_kg_per_week is not None else None

    if goal_status == InsightsGoalStatus.REACHED:
        return []
    if rate_energy is None or rate_energy == 0:
        return []
    effective_rate = _effective_rate_toward_goal_kg_per_week(
        goal_type,
        projected_weight_kg=projected_weight_kg,
        target_weight_kg=target_weight_kg,
        rate_kg_per_week=rate_energy,
    )
    if effective_rate is None:
        return []

    end_date = _goal_projection_end_date(
        window.effective_end,
        eta_date_from_weight,
        eta_date_from_energy,
    )
    if end_date is None:
        return []

    return _extend_projection_points(
        goal_type=goal_type,
        target_weight_kg=target_weight_kg,
        projected_weight_kg=projected_weight_kg,
        rate_energy=rate_energy,
        effective_end=window.effective_end,
        end_date=end_date,
    )


def _extend_projection_points(  # noqa: PLR0913
    *,
    goal_type: BodyGoalType,
    target_weight_kg: Decimal,
    projected_weight_kg: Decimal,
    rate_energy: Decimal,
    effective_end: date,
    end_date: date,
) -> list[InsightsGoalProjectionPoint]:
    """自 effective_end 隔天逐日線性延伸，朝目標夾限，抵達目標當天即停止。"""
    points: list[InsightsGoalProjectionPoint] = []
    day = effective_end + timedelta(days=1)
    while day <= end_date:
        days_offset = (day - effective_end).days
        raw = decimal_round(
            projected_weight_kg + rate_energy * Decimal(days_offset) / Decimal(7),
            2,
        )
        clamped = decimal_round(
            _clamp_projected_toward_target(goal_type, target_weight_kg, raw),
            2,
        )
        points.append(InsightsGoalProjectionPoint(target_date=day, projected_weight_kg=clamped))
        if _projection_reached_target(goal_type, clamped, target_weight_kg):
            break
        day += timedelta(days=1)
    return points


def _projection_reached_target(goal_type: BodyGoalType, weight_kg: Decimal, target_weight_kg: Decimal) -> bool:
    if goal_type == BodyGoalType.CUT:
        return weight_kg <= target_weight_kg
    if goal_type == BodyGoalType.BULK:
        return weight_kg >= target_weight_kg
    return goal_type == BodyGoalType.MAINTAIN and weight_kg == target_weight_kg


def _build_progress_ratio(
    goal_type: BodyGoalType,
    target_weight_kg: Decimal,
    weight: InsightsWeightSummary,
    projected_weight_kg: Decimal,
) -> float | None:
    """目標達成進度比例（0~1）；僅 CUT/BULK 且方向正確時計算，否則 None。"""
    if goal_type == BodyGoalType.CUT and weight.start_weight_kg > target_weight_kg:
        denom = weight.start_weight_kg - target_weight_kg
        return float(decimal_round((weight.start_weight_kg - projected_weight_kg) / denom, 4))
    if goal_type == BodyGoalType.BULK and weight.start_weight_kg < target_weight_kg:
        denom = target_weight_kg - weight.start_weight_kg
        return float(decimal_round((projected_weight_kg - weight.start_weight_kg) / denom, 4))
    return None


def _build_rates(weight: InsightsWeightSummary, projected_change_kg: Decimal) -> tuple[Decimal | None, Decimal | None]:
    """實測與能量推估兩軌的週變化率（kg/週），全程維持 Decimal。"""
    rate_weight: Decimal | None = None
    if weight.measured_span_days > 0:
        rate_weight = weight.measured_change_kg / (Decimal(weight.measured_span_days) / Decimal(7))

    rate_energy: Decimal | None = None
    if weight.full_span_days > 0:
        rate_energy = projected_change_kg / (Decimal(weight.full_span_days) / Decimal(7))

    return rate_weight, rate_energy


def _build_eta(  # noqa: PLR0913
    *,
    goal_type: BodyGoalType,
    remaining: Decimal,
    rate_weight: Decimal | None,
    rate_energy: Decimal | None,
    goal_status: InsightsGoalStatus,
    projected_weight_kg: Decimal,
    target_weight_kg: Decimal,
    effective_end: date,
) -> tuple[float | None, float | None, date | None, date | None]:
    """兩軌（實測 vs 能量推估）ETA 週數與預估達標日期。

    輸出：(eta_weeks_from_weight, eta_weeks_from_energy, eta_date_from_weight, eta_date_from_energy)。
    """
    duration_weight = _eta_duration_weeks(
        goal_type, remaining, rate_weight, goal_status, projected_weight_kg, target_weight_kg
    )
    duration_energy = _eta_duration_weeks(
        goal_type, remaining, rate_energy, goal_status, projected_weight_kg, target_weight_kg
    )
    return (
        _display_eta_weeks(duration_weight),
        _display_eta_weeks(duration_energy),
        _eta_date(effective_end, duration_weight),
        _eta_date(effective_end, duration_energy),
    )


class _GoalEta(NamedTuple):
    """兩軌 ETA 週數／日期與其後的體重推估延伸點。"""

    weeks_from_weight: float | None
    weeks_from_energy: float | None
    date_from_weight: date | None
    date_from_energy: date | None
    projection_extension: list[InsightsGoalProjectionPoint]


def _build_goal_eta(  # noqa: PLR0913
    *,
    goal_type: BodyGoalType,
    remaining: Decimal,
    rate_weight: Decimal | None,
    rate_energy: Decimal | None,
    goal_status: InsightsGoalStatus,
    projected_weight_kg: Decimal,
    target_weight_kg: Decimal,
    window: _EffectiveWindow,
) -> _GoalEta:
    """組合 ETA（實測 vs 能量推估）與 effective_end 之後的推估延伸。"""
    weeks_weight, weeks_energy, date_weight, date_energy = _build_eta(
        goal_type=goal_type,
        remaining=remaining,
        rate_weight=rate_weight,
        rate_energy=rate_energy,
        goal_status=goal_status,
        projected_weight_kg=projected_weight_kg,
        target_weight_kg=target_weight_kg,
        effective_end=window.effective_end,
    )
    extension = _build_goal_projection_extension(
        goal_type=goal_type,
        target_weight_kg=target_weight_kg,
        goal_status=goal_status,
        rate_energy_kg_per_week=rate_energy,
        projected_weight_kg=projected_weight_kg,
        window=window,
        eta_date_from_weight=date_weight,
        eta_date_from_energy=date_energy,
    )
    return _GoalEta(weeks_weight, weeks_energy, date_weight, date_energy, extension)


def _build_goal_progress(
    *,
    goal_type: BodyGoalType,
    target_weight_kg: Decimal | float,
    weight: InsightsWeightSummary,
    window: _EffectiveWindow,
) -> InsightsGoalProgress | None:
    """目標體重進度、週變化率、預估達標週數／日期。

    前提：profile 有 target_weight_kg 且 weight 摘要可算。影響 API：`goal_progress` 區塊。
    延伸區攝取未知、體重無投影時回傳 None（L-072）。
    """
    projected_weight_kg = weight.projected_weight_kg
    projected_change_kg = weight.projected_change_kg
    if projected_weight_kg is None or projected_change_kg is None:
        return None
    target_weight_kg = to_decimal(target_weight_kg)
    remaining = _remaining_kg(goal_type, target_weight_kg, projected_weight_kg)
    goal_status = _goal_status(goal_type, target_weight_kg, projected_weight_kg)
    progress_ratio = _build_progress_ratio(goal_type, target_weight_kg, weight, projected_weight_kg)
    rate_weight, rate_energy = _build_rates(weight, projected_change_kg)

    eta = _build_goal_eta(
        goal_type=goal_type,
        remaining=remaining,
        rate_weight=rate_weight,
        rate_energy=rate_energy,
        goal_status=goal_status,
        projected_weight_kg=projected_weight_kg,
        target_weight_kg=target_weight_kg,
        window=window,
    )

    return InsightsGoalProgress(
        goal_status=goal_status,
        target_weight_kg=target_weight_kg,
        start_weight_kg=weight.start_weight_kg,
        last_measured_weight_kg=weight.last_measured_weight_kg,
        projected_weight_kg=projected_weight_kg,
        remaining_kg=remaining,
        progress_ratio=progress_ratio,
        rate_from_weight_kg_per_week=(float(decimal_round(rate_weight, 4)) if rate_weight is not None else None),
        rate_from_energy_kg_per_week=(float(decimal_round(rate_energy, 4)) if rate_energy is not None else None),
        eta_weeks_from_weight=eta.weeks_from_weight,
        eta_weeks_from_energy=eta.weeks_from_energy,
        eta_date_from_weight=eta.date_from_weight,
        eta_date_from_energy=eta.date_from_energy,
        projection_extension=eta.projection_extension,
    )


def _remaining_kg(
    goal_type: BodyGoalType,
    target_weight_kg: Decimal | float,
    projected_weight_kg: Decimal | float,
) -> Decimal:
    """離目標體重還差幾 kg（方向依 cut/bulk/maintain 定義）。"""
    target = to_decimal(target_weight_kg)
    projected = to_decimal(projected_weight_kg)
    if goal_type == BodyGoalType.CUT:
        return decimal_round(projected - target, 2)
    if goal_type == BodyGoalType.BULK:
        return decimal_round(target - projected, 2)
    return decimal_round(abs(projected - target), 2)


def _goal_status(
    goal_type: BodyGoalType,
    target_weight_kg: Decimal | float,
    projected_weight_kg: Decimal | float,
) -> InsightsGoalStatus:
    """是否已達目標體重（依推估終點體重判斷）。"""
    target = to_decimal(target_weight_kg)
    projected = to_decimal(projected_weight_kg)
    if goal_type == BodyGoalType.CUT and projected <= target:
        return InsightsGoalStatus.REACHED
    if goal_type == BodyGoalType.BULK and projected >= target:
        return InsightsGoalStatus.REACHED
    if goal_type == BodyGoalType.MAINTAIN and abs(projected - target) < Decimal("0.1"):
        return InsightsGoalStatus.REACHED
    return InsightsGoalStatus.IN_PROGRESS


def _effective_rate_toward_goal_kg_per_week(
    goal_type: BodyGoalType,
    *,
    projected_weight_kg: Decimal | float,
    target_weight_kg: Decimal | float,
    rate_kg_per_week: Decimal | float,
) -> Decimal | None:
    """週變化率是否朝向目標；是則回傳正值（kg/週，取絕對量供 ETA 除法）。"""
    projected = to_decimal(projected_weight_kg)
    target = to_decimal(target_weight_kg)
    rate = to_decimal(rate_kg_per_week)

    if goal_type == BodyGoalType.CUT:
        need_loss = True
    elif goal_type == BodyGoalType.BULK:
        need_loss = False
    elif projected > target:
        need_loss = True
    elif projected < target:
        need_loss = False
    else:
        return None  # MAINTAIN 且已於目標體重

    going_toward = rate < 0 if need_loss else rate > 0
    return abs(rate) if going_toward else None


def _eta_duration_weeks(  # noqa: PLR0913
    goal_type: BodyGoalType,
    remaining_kg: Decimal | float,
    rate_kg_per_week: Decimal | float | None,
    goal_status: InsightsGoalStatus,
    projected_weight_kg: Decimal | float,
    target_weight_kg: Decimal | float,
) -> Decimal | None:
    """以未四捨五入週數表示達標所需duration；已達標或方向錯誤則None。"""
    remaining = to_decimal(remaining_kg)
    rate = to_decimal(rate_kg_per_week) if rate_kg_per_week is not None else None
    if goal_status == InsightsGoalStatus.REACHED:
        return None
    if rate is None or rate == 0:
        return None
    if remaining <= 0:
        return None
    effective_rate = _effective_rate_toward_goal_kg_per_week(
        goal_type,
        projected_weight_kg=projected_weight_kg,
        target_weight_kg=target_weight_kg,
        rate_kg_per_week=rate,
    )
    if effective_rate is None:
        return None
    return remaining / to_decimal(effective_rate)


def _display_eta_weeks(eta_duration_weeks: Decimal | None) -> float | None:
    """將精確duration轉為API顯示用兩位週數。"""
    if eta_duration_weeks is None:
        return None
    return float(decimal_round(eta_duration_weeks, 2))


def _eta_date(effective_end: date, eta_duration_weeks: Decimal | None) -> date | None:
    """以精確duration向上取第一個可達標曆日。"""
    if eta_duration_weeks is None:
        return None
    duration_days = eta_duration_weeks * Decimal(7)
    calendar_days = int(duration_days.to_integral_value(rounding=ROUND_CEILING))
    try:
        return effective_end + timedelta(days=calendar_days)
    except OverflowError:
        return None  # 推估日期超出 date.max，視為無法推估（M-020）


def _verdict_for_goal(goal_type: BodyGoalType, avg_balance: Decimal) -> InsightsVerdict:
    """依飲食目標與區間平均熱量差（adjusted 軌）判定 on_track / off_track / mixed。

    計畫遵從：cut符合或低於target；bulk符合或高於target；maintain接近target。
    前端依 status + code 顯示文案。
    """
    rules: dict[BodyGoalType, list[tuple[bool, InsightsVerdictStatus, InsightsVerdictCode]]] = {
        BodyGoalType.CUT: [
            (avg_balance <= 0, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.CUT_DEFICIT_OK),
            (avg_balance > Decimal(50), InsightsVerdictStatus.OFF_TRACK, InsightsVerdictCode.CUT_SURPLUS),
        ],
        BodyGoalType.BULK: [
            (avg_balance >= 0, InsightsVerdictStatus.ON_TRACK, InsightsVerdictCode.BULK_SURPLUS_OK),
            (avg_balance < Decimal(-50), InsightsVerdictStatus.OFF_TRACK, InsightsVerdictCode.BULK_DEFICIT),
        ],
        BodyGoalType.MAINTAIN: [
            (
                abs(avg_balance) <= Decimal(100),
                InsightsVerdictStatus.ON_TRACK,
                InsightsVerdictCode.MAINTAIN_BALANCED,
            ),
        ],
    }
    default_codes: dict[BodyGoalType, InsightsVerdictCode] = {
        BodyGoalType.CUT: InsightsVerdictCode.CUT_NEAR_MAINTENANCE,
        BodyGoalType.BULK: InsightsVerdictCode.BULK_NEAR_MAINTENANCE,
        BodyGoalType.MAINTAIN: InsightsVerdictCode.MAINTAIN_DRIFT,
    }
    for matched, status, code in rules.get(goal_type, []):
        if matched:
            return InsightsVerdict(status=status, code=code)
    return InsightsVerdict(status=InsightsVerdictStatus.MIXED, code=default_codes[goal_type])


def _apply_tdee_verdict_code(
    verdict: InsightsVerdict,
    tdee_calibration: InsightsTdeeCalibration | None,
) -> InsightsVerdict:
    """在既有 goal verdict 上疊加 TDEE 校正 code（僅改 code、不動 status）。"""
    if verdict.status == InsightsVerdictStatus.INSUFFICIENT_DATA:
        return verdict
    if tdee_calibration is None or tdee_calibration.confidence == InsightsCalibrationConfidence.LOW:
        return verdict
    delta = tdee_calibration.tdee_delta_per_day
    if delta is None:
        return verdict
    if delta > TDEE_CALIBRATION_DELTA_THRESHOLD:
        return InsightsVerdict(
            status=verdict.status,
            code=InsightsVerdictCode.TDEE_HIGHER_THAN_FORMULA,
        )
    if delta < -TDEE_CALIBRATION_DELTA_THRESHOLD:
        return InsightsVerdict(
            status=verdict.status,
            code=InsightsVerdictCode.TDEE_LOWER_THAN_FORMULA,
        )
    return verdict


def _build_verdict(
    *,
    meta: InsightsMeta,
    energy: InsightsEnergySummary | None,
    goal_type: BodyGoalType,
    tdee_calibration: InsightsTdeeCalibration | None = None,
) -> InsightsVerdict:
    """組裝區間總評；資料不足時回傳 INSUFFICIENT_* code。

    影響 API：`verdict`（一定有值，可能為資料不足）。
    """
    if meta.body_record_count == 0:
        return InsightsVerdict(
            status=InsightsVerdictStatus.INSUFFICIENT_DATA,
            code=InsightsVerdictCode.INSUFFICIENT_BODY_METRIC,
        )
    if not meta.can_compute_energy or energy is None or energy.adjusted is None:
        return InsightsVerdict(
            status=InsightsVerdictStatus.INSUFFICIENT_DATA,
            code=InsightsVerdictCode.INSUFFICIENT_ENERGY,
        )
    verdict = _verdict_for_goal(goal_type, energy.adjusted.avg_balance_per_day)
    return _apply_tdee_verdict_code(verdict, tdee_calibration)


def _summarize_daily_series(
    params: EnergyBalanceInsightsParams,
    series: _DailySeriesResult,
) -> _SummaryResult:
    """步驟 7～11：`execute` 的摘要階段——energy/weight/reference/goal_progress/tdee_calibration/verdict。"""
    daily = series.daily
    window = series.window
    profile = series.profile
    goal_type = series.goal_type

    energy = _summarize_energy(daily) if window.can_compute_energy else None
    weight = _summarize_weight(window, daily, window.body_logs_in_query)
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
    tdee_calibration = _build_tdee_calibration(window=window, weight=weight, daily=daily, locf=series.locf)
    if (
        tdee_calibration is not None
        and tdee_calibration.confidence != InsightsCalibrationConfidence.LOW
        and tdee_calibration.calibrated_target_kcal is not None
    ):
        daily = _apply_calibrated_target_to_daily(daily, tdee_calibration.calibrated_target_kcal)
    meta = _build_meta(params, window, series.consumed_maps, goal_type)
    verdict = _build_verdict(meta=meta, energy=energy, goal_type=goal_type, tdee_calibration=tdee_calibration)

    return _SummaryResult(
        daily=daily,
        meta=meta,
        weight=weight,
        energy=energy,
        reference=reference,
        goal_progress=goal_progress,
        tdee_calibration=tdee_calibration,
        verdict=verdict,
    )
