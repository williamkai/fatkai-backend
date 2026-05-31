# app/api/v1/docs/finance_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, NotFoundError

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)
_NOT_FOUND_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="資源不存在"),
)
_WRITE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    _NOT_FOUND_RESPONSES | doc_from_exc(AccessDeniedError, description="無寫入權限（嘗試修改系統資源）"),
)


# =========================================
#  Accounts
# =========================================
ACCOUNT_LIST_SUMMARY = "列出所有帳戶"
ACCOUNT_LIST_DESC = """
## 功能說明
取得目前使用者的所有記帳帳戶列表，包含餘額與信用卡設定。

## 帳戶類型 (`account_type`)
`cash` / `bank` / `ewallet` / `credit_card` / `loan` / `investment` / `savings`

## 帳戶性質 (`account_nature`)
- `asset`：資產帳戶（如現金、銀行存款）
- `liability`：負債帳戶（如信用卡、貸款）
"""

ACCOUNT_CREATE_SUMMARY = "新增帳戶"
ACCOUNT_CREATE_DESC = """
## 功能說明
建立新的記帳帳戶。

## 初始餘額
建立時可設定 `initial_balance`，系統會同步將 `current_balance` 設為相同值。
之後 `current_balance` 由交易自動維護，勿直接修改。

## 信用卡設定
`account_type=credit_card` 時可傳入 `credit_card_settings`，設定信用額度、結帳日、繳款截止日等。
"""

ACCOUNT_GET_SUMMARY = "取得單一帳戶"
ACCOUNT_GET_DESC = "透過 `account_id` 取得帳戶詳細資訊。"

ACCOUNT_UPDATE_SUMMARY = "修改帳戶"
ACCOUNT_UPDATE_DESC = """
## 功能說明
修改帳戶名稱、備註，或更新信用卡設定。

## 限制
- `account_type` / `account_nature` / `currency` / `initial_balance` 建立後不可修改。
- 如需調整 `current_balance`，請建立一筆 `adjustment_add` 或 `adjustment_sub` 類型交易。
"""

ACCOUNT_DELETE_SUMMARY = "刪除帳戶"
ACCOUNT_DELETE_DESC = """
## 功能說明
軟刪除帳戶。帳戶下的歷史交易不受影響，仍可查詢。
"""

ACCOUNT_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
ACCOUNT_ITEM_RESPONSES = _NOT_FOUND_RESPONSES


# =========================================
#  Categories
# =========================================
CATEGORY_LIST_SUMMARY = "列出收支分類"
CATEGORY_LIST_DESC = """
## 功能說明
取得系統預設分類與使用者自訂分類的完整清單。可透過 `category_type` 篩選 `income` 或 `expense`。

## 階層結構
分類最多兩層：頂層分類（`parent_id=null`）與子分類（`parent_id` 指向頂層）。
"""

CATEGORY_CREATE_SUMMARY = "新增自訂分類"
CATEGORY_CREATE_DESC = """
## 功能說明
建立自訂收支分類。系統預設分類由系統初始化，使用者無法建立 `is_system=true` 的分類。

## 階層規則
- 最多兩層：若提供 `parent_id`，則建立子分類。
- 子分類的 `category_type` 必須與父層相同。
"""

CATEGORY_UPDATE_SUMMARY = "修改自訂分類"
CATEGORY_UPDATE_DESC = "僅可修改使用者自訂分類的名稱、圖示、顏色與排序。系統分類不可修改。"

CATEGORY_DELETE_SUMMARY = "刪除自訂分類"
CATEGORY_DELETE_DESC = "刪除使用者自訂分類。系統分類不可刪除。"

CATEGORY_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
CATEGORY_ITEM_RESPONSES = _WRITE_RESPONSES


# =========================================
#  Transactions
# =========================================
TX_LIST_SUMMARY = "列出交易記錄"
TX_LIST_DESC = """
## 功能說明
分頁列出使用者的交易記錄，支援多條件篩選。

## 交易類型 (`transaction_type`)
- `income`：收入，帳戶餘額增加
- `expense`：支出，帳戶餘額減少
- `transfer`：轉帳，來源帳戶減少、目標帳戶增加
- `adjustment_add`：餘額調整增加，帳戶 `current_balance` 加上 `amount`
- `adjustment_sub`：餘額調整減少，帳戶 `current_balance` 減去 `amount`
"""

TX_CREATE_SUMMARY = "新增交易"
TX_CREATE_DESC = """
## 功能說明
建立新交易並自動更新相關帳戶餘額與財務目標進度。整個操作為原子性（全成功或全失敗）。

## 類型說明
- `income` / `expense`：`category_id` 必填；`amount` 為正數。
- `transfer`：`transfer_account_id` 必填，不可與 `account_id` 相同。
- `adjustment_add` / `adjustment_sub`：不需 `category_id`；帳戶餘額加上或減去 `amount`，刪除後可完全回滾。

## 財務目標連結
可選填 `goal_id` 將此交易與儲蓄目標連結，系統會自動累計目標進度。
"""

TX_GET_SUMMARY = "取得單一交易"
TX_GET_DESC = "透過 `tx_id` 取得交易詳細資訊。"

TX_UPDATE_SUMMARY = "修改交易"
TX_UPDATE_DESC = """
## 功能說明
修改交易的金額、時間、描述、分類等欄位，系統自動重新計算帳戶餘額。

## 限制
`account_id` / `transfer_account_id` / `transaction_type` 建立後不可修改。若需更改，請刪除後重建。
"""

TX_DELETE_SUMMARY = "刪除交易"
TX_DELETE_DESC = """
## 功能說明
軟刪除交易並回滾帳戶餘額（所有類型皆可完整回滾，包含 `adjustment_add` / `adjustment_sub`）。
若交易關聯了財務目標，目標的 `current_amount` 也會同步扣減。
"""

TX_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
TX_ITEM_RESPONSES = _NOT_FOUND_RESPONSES


# =========================================
#  Budgets
# =========================================
BUDGET_LIST_SUMMARY = "列出預算"
BUDGET_LIST_DESC = "列出使用者的所有預算，可依 `is_active` 篩選啟用狀態。"

BUDGET_CREATE_SUMMARY = "新增預算"
BUDGET_CREATE_DESC = """
## 功能說明
建立新預算，同時設定各分類的預算上限 (`items`)。

## 週期類型
- `monthly`：`billing_start_day` 為每月起算日（1~31）
- `yearly`：`billing_start_day` 為起算月份（1~12）
"""

BUDGET_SUMMARIES_SUMMARY = "取得所有啟用中預算摘要"
BUDGET_SUMMARIES_DESC = """
## 功能說明
批次取得所有啟用中預算的本期執行摘要，一次請求取代多次個別 `/{id}/summary` 呼叫。
適合用於預算總覽頁面或 Dashboard。
"""

BUDGET_SUMMARY_SUMMARY = "取得預算本期摘要"
BUDGET_SUMMARY_DESC = """
## 功能說明
計算指定預算在**本期**的已用金額與剩餘額度。

本期範圍由 `period_type` + `billing_start_day` 動態計算，每次呼叫均為即時計算。
"""

BUDGET_UPDATE_SUMMARY = "修改預算"
BUDGET_UPDATE_DESC = "修改預算名稱、起算日、總上限或啟用狀態。分類明細 (`items`) 請個別管理。"

BUDGET_DELETE_SUMMARY = "刪除預算"
BUDGET_DELETE_DESC = "刪除預算及其所有分類明細。已發生的交易不受影響。"

BUDGET_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
BUDGET_ITEM_RESPONSES = _NOT_FOUND_RESPONSES


# =========================================
#  Goals
# =========================================
GOAL_LIST_SUMMARY = "列出財務目標"
GOAL_LIST_DESC = "列出使用者的財務目標，可依 `status` 篩選 (`active` / `completed` / `archived`)。"

GOAL_CREATE_SUMMARY = "新增財務目標"
GOAL_CREATE_DESC = """
## 功能說明
建立儲蓄目標。`current_amount` 初始為 0，由關聯交易自動累計。
達成 `target_amount` 時系統自動將狀態更新為 `completed`。
"""

GOAL_UPDATE_SUMMARY = "修改財務目標"
GOAL_UPDATE_DESC = """
## 功能說明
修改目標名稱、金額、日期或狀態。

`current_amount` 由系統維護，不可透過此 API 修改。
若需手動調整，請建立一筆關聯此目標的 `adjustment_add` 或 `adjustment_sub` 交易。
"""

GOAL_DELETE_SUMMARY = "刪除財務目標"
GOAL_DELETE_DESC = "軟刪除財務目標。已關聯此目標的歷史交易 `goal_id` 欄位仍保留紀錄。"

GOAL_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
GOAL_ITEM_RESPONSES = _NOT_FOUND_RESPONSES


# =========================================
#  Dashboard & Reports
# =========================================
DASHBOARD_SUMMARY = "財務儀表板"
DASHBOARD_DESC = """
## 功能說明
一次性整合取得財務概覽資料，包含：
- **淨資產**：資產帳戶總和 - 負債帳戶總和
- **本月收支**：本月收入、支出與結餘
- **所有帳戶**：含最新餘額
- **近期交易**：最近 5 筆
- **預算摘要**：所有啟用中預算的本期執行狀況
- **進行中目標**：達成進度
"""

MONTHLY_REPORT_SUMMARY = "月收支報表"
MONTHLY_REPORT_DESC = """
## 功能說明
取得指定年月的收入與支出分類佔比，適合用於圓餅圖視覺化。
"""

TREND_REPORT_SUMMARY = "月趨勢報表"
TREND_REPORT_DESC = """
## 功能說明
取得最近 N 個月的收支趨勢，適合用於折線圖或長條圖。
預設取最近 6 個月，最多 24 個月。
"""

REPORT_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
