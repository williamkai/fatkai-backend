from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import (
    BASE_RESPONSES,
    BUSINESS_ERROR_RESPONSES,
    CONFLICT_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)

GOAL_LIST_SUMMARY = "列出財務目標"
GOAL_LIST_DESC = "列出使用者的財務目標，可依 `status` 篩選 (`active` / `completed` / `archived`)。"

GOAL_CREATE_SUMMARY = "新增財務目標"
GOAL_CREATE_DESC = """
## 功能說明
建立儲蓄目標。須綁定**葉子帳戶**（`linked_account_id` 必填）；進度 = 綁定帳戶餘額。
達成 `target_amount` 時系統自動將狀態更新為 `completed`。
達標後可繼續累積、調高目標金額，或手動標記 `archived` 結束封存。
"""

GOAL_GET_SUMMARY = "取得單一財務目標"
GOAL_GET_DESC = "透過 `goal_id` 取得財務目標詳細資訊與達成進度。"

GOAL_UPDATE_SUMMARY = "修改財務目標"
GOAL_UPDATE_DESC = """
## 功能說明
修改目標名稱、金額、日期、綁定帳戶或狀態。

`current_amount` 由綁定帳戶餘額決定，不可透過此 API 手動修改。
若要結束該目標生命週期，請更新 `status=archived`。

## 狀態規則
- `archived`：唯一可手動設定的結束狀態；封存後不再隨餘額變動。
- `active`／`completed`：未封存時一律依綁定帳戶餘額推導（餘額 ≥ 目標金額為 `completed`）。
  送出 `status=completed` 但餘額未達標時，回應仍為 `active`；
  解除封存時送 `active` 或 `completed` 皆可，結果同樣依餘額決定。
"""

GOAL_DELETE_SUMMARY = "刪除財務目標"
GOAL_DELETE_DESC = "軟刪除財務目標。刪除後自列表隱藏，目標歷史資料仍保留。"

GOAL_SYNC_SUMMARY = "同步財務目標異動（PWA 本地鏡像）"
GOAL_SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的目標，**包含已刪除的目標**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
"""

GOAL_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
GOAL_ITEM_RESPONSES = NOT_FOUND_RESPONSES
GOAL_WRITE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | BUSINESS_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
