from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import (
    BASE_RESPONSES,
    BUSINESS_ERROR_RESPONSES,
    CONFLICT_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)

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
建立新交易並自動更新相關帳戶餘額與綁定目標進度。整個操作為原子性（全成功或全失敗）。

## 共通規則
- 所有類型的 `amount` 都必須大於 0；方向由 `transaction_type` 決定。
- 不適用的欄位會被清除：`transfer` 的 `category_id`、非 `transfer` 的 `transfer_account_id` 一律存為 `null`。

## 類型說明
- `income` / `expense`：`category_id` 必填。
- `transfer`：`transfer_account_id` 必填，不可與 `account_id` 相同。
- `adjustment_add` / `adjustment_sub`：不需 `category_id`；帳戶餘額加上或減去 `amount`，刪除後可完全回滾。
"""

TX_GET_SUMMARY = "取得單一交易"
TX_GET_DESC = "透過 `tx_id` 取得交易詳細資訊。"

TX_UPDATE_SUMMARY = "修改交易"
TX_UPDATE_DESC = """
## 功能說明
修改交易的金額、時間、描述、分類等欄位，系統自動重新計算帳戶餘額。

## 欄位省略與 null
- 省略的欄位不變更。
- `amount`、`transaction_at`、`category_id` 不可設為 `null`（回 422）；`amount` 仍須大於 0。
- `merchant`、`description`、`note` 送 `null` 代表清除該欄位。

## 限制
`account_id` / `transfer_account_id` / `transaction_type` 建立後不可修改。若需更改，請刪除後重建。
只要任一參與帳戶已封存，歷史交易仍可讀取，但不可修改；請先明確重新啟用全部參與帳戶。
"""

TX_DELETE_SUMMARY = "刪除交易"
TX_DELETE_DESC = """
## 功能說明
軟刪除交易並回滾帳戶餘額（所有類型皆可完整回滾，包含 `adjustment_add` / `adjustment_sub`）。
綁定帳戶的財務目標進度將隨帳戶餘額同步更新。
只要任一參與帳戶已封存，歷史交易仍可讀取，但不可刪除；請先明確重新啟用全部參與帳戶。
"""

TX_SYNC_SUMMARY = "同步交易異動（PWA 本地鏡像）"
TX_SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的交易，**包含已刪除的交易**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
"""

TX_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
TX_ITEM_RESPONSES = NOT_FOUND_RESPONSES
TX_WRITE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | BUSINESS_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
