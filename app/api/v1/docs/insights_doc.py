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
"""
ENERGY_BALANCE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
