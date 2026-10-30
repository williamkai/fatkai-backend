from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.finance._shared import BASE_RESPONSES, BUSINESS_ERROR_RESPONSES, NOT_FOUND_RESPONSES
from app.core.exceptions.types import RateLimitError

BUDGET_LIST_SUMMARY = "列出預算"
BUDGET_LIST_DESC = "列出使用者的所有預算，可依 `is_active` 篩選啟用狀態。"

BUDGET_CREATE_SUMMARY = "新增預算"
BUDGET_CREATE_DESC = """
## 功能說明
建立新預算，同時設定各分類的預算上限 (`items`)。

`items` 內的分類只能綁定**支出分類**（`expense`）；綁定收入分類回 `400`。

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

BUDGET_GET_SUMMARY = "取得單一預算"
BUDGET_GET_DESC = "透過 `budget_id` 取得預算詳細資訊（含分類明細）。"

BUDGET_UPDATE_SUMMARY = "修改預算"
BUDGET_UPDATE_DESC = """
修改預算名稱、起算日、總上限或啟用狀態。本 API 無個別 item 端點。
`items` 內的分類同樣只能是**支出分類**，否則回 `400`。

| 欄位 | 省略 | `null` | 其他 |
|---|---|---|---|
| `total_limit_amount` | 不變更 | 清除總預算上限 | 設定新上限 |
| `items` | 不變更 | 不變更（同省略） | 全量替換分類明細（先刪後建）；`[]` 清空所有明細 |
| `name`／`billing_start_day`／`is_active` | 不變更 | `422` | 設定新值 |
"""

BUDGET_DELETE_SUMMARY = "刪除預算"
BUDGET_DELETE_DESC = "刪除預算及其所有分類明細。已發生的交易不受影響。"

BUDGET_SYNC_SUMMARY = "同步預算異動（PWA 本地鏡像）"
BUDGET_SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的預算（含分類明細 `items`），**包含已刪除的預算**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
"""

BUDGET_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
BUDGET_ITEM_RESPONSES = NOT_FOUND_RESPONSES
BUDGET_WRITE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES
    | BUSINESS_ERROR_RESPONSES
    | doc_from_exc(RateLimitError, description="預算建立／修改次數超過限制"),
)
