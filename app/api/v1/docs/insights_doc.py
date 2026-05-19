# app/api/v1/docs/insights_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, PERMISSION_ERROR_403, VALIDATION_ERROR_422

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)

ENERGY_BALANCE_SUMMARY = "綜合分析：熱量平衡與體重推估"
ENERGY_BALANCE_DESC = """
## 功能說明
整合體態快照（LOCF 目標熱量）、飲食日加總與使用者目標，回傳區間內逐日熱量差、體重推估與摘要。

## 查詢參數
- `start_date` / `end_date`：曆日區間（含首尾），最長 365 日，與飲食分析一致。

## 資料語意
- **有效區間起日** = max(查詢起日, 查詢區間內第一筆體態日)
- 缺飲食紀錄日得以有效區間內「有紀錄日」平均攝取補值（`imputed`）
- 目標熱量：`target_calories ?? tdee`（體態快照，不重新計算 TDEE）
- **圖表標灰**：請依 `daily[].consumed_source`（`imputed` 或 `null` 表示非實際紀錄日）
- **`daily.formula_tdee_kcal`**：當日 LOCF 快照的公式 TDEE（不含 calorie_offset）
- **`daily.bmr_kcal`**：當日 LOCF 快照 BMR；前端維持帶為 `bmr_kcal`～`formula_tdee_kcal`
- **`daily.calibrated_target_kcal`**：校正後建議目標；僅 `tdee_calibration.confidence` 非 low 時填入
- **`energy.*` 雙軌累積**：`total_target_kcal` / `total_balance_kcal` 為相對**飲食計畫**；`total_maintenance_kcal` / `total_balance_vs_maintenance_kcal` 為相對**維持體重 TDEE**（`formula_tdee`）。`balance_kcal`、`verdict` 仍以計畫目標為準。

## 個人化 TDEE 校正（`tdee_calibration`）
- 啟用條件：區間內 ≥2 筆體態、實測區間（first→last body）至少有 recorded 飲食、`measured_span_days > 0`
- 反推攝取：**recorded + imputed**（與 `energy.adjusted` 同假設）；`confidence` 仍依 **recorded** 天數與覆蓋率
- 使用 adjusted 攝取 + **實測體重變化** 反推 `actual_tdee_per_day`，與 LOCF **目標熱量**日均值比對得 `tdee_delta_per_day`
- `calibrated_target_kcal` = 反推 TDEE + calorie_offset（未套用 BMR 下限）
- `locf_bmr_kcal`：last_body 日 LOCF 快照 BMR，供前端 `max(calibrated, bmr)` 與文案
- `confidence`：high（≥14 天 recorded 且覆蓋率 ≥80%）、medium（≥7 天且 ≥50%）、否則 low
- 區間總評 `verdict.code` 在可信度高時可附 TDEE 校正 code
"""
ENERGY_BALANCE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
