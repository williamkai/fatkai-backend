from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import BASE_RESPONSES, NOT_FOUND_RESPONSES

ACCOUNT_LIST_SUMMARY = "列出所有帳戶"
ACCOUNT_LIST_DESC = """
## 功能說明
取得目前使用者的所有記帳帳戶列表（不含已封存帳戶）
包含餘額、父子階層（`parent_id` / `children` / `is_leaf`）與信用卡設定。

## 父子帳戶
- `is_leaf=false` 表示有子帳的父帳；`current_balance` 為父帳**自有餘額**（未分配池）
- `family_balance` = `current_balance` + `children_balance_sum`（本戶總額）
- 父帳與子帳**皆可**記帳／轉帳／綁定目標（`is_bookable=true`）

## 帳戶類型 (`account_type`)
`cash` / `bank` / `ewallet` / `credit_card` / `loan` / `investment` / `savings`

## 帳戶性質 (`account_nature`)
- `asset`：資產帳戶（如現金、銀行存款）；`current_balance` = 擁有多少錢
- `liability`：負債帳戶（如信用卡、貸款）；`current_balance` = **欠款金額（正數）**

`credit_card` / `loan` 建立時後端會強制 `account_nature=liability`。
"""

ACCOUNT_CREATE_SUMMARY = "新增帳戶"
ACCOUNT_CREATE_DESC = """
## 功能說明
建立新的記帳帳戶。傳入 `parent_id` 可建立**子帳戶**（繼承父帳類型與幣別）。

## 子帳戶分割
- 在原帳下建子帳，**不新建父帳、不改名**
- 子帳 `initial_balance` 須為 `0`；從父帳撥款請另呼叫 `POST /transactions`（`transfer`）
- v1 不支援信用卡／貸款父子帳
- 父帳與子帳皆可記帳

## 初始餘額 (`initial_balance`)
建立時可設定，系統會同步將 `current_balance` 設為相同值，之後由交易自動維護。

- **資產帳戶**：期初餘額（擁有多少錢）
- **負債帳戶**（信用卡／貸款）：**期初欠款**（欠多少錢，正數）

## 負債帳戶與交易
- 刷卡消費（`expense` 記在信用卡）→ 欠款 **增加**
- 繳卡（`transfer`：銀行 → 信用卡）→ 信用卡欠款 **減少**
- 繳款金額不可超過目前欠款，否則 API 回傳業務錯誤

## 信用卡設定
`account_type=credit_card` 時可傳入 `credit_card_settings`。
`credit_limit` 為信用上限，僅供 UI 計算可用額度（`credit_limit − current_balance`），後端不參與餘額計算。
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

ACCOUNT_DELETE_SUMMARY = "封存帳戶"
ACCOUNT_DELETE_DESC = """
## 功能說明
封存帳戶（設 `deleted_at`，自列表隱藏）。

- 帳戶下的歷史交易**保留**，報表與交易列表仍可查詢
- 有交易紀錄的帳戶無法硬刪（FK RESTRICT），故採封存
- 封存後可建立**同名**新帳戶（新 id、新餘額起算）
"""

ACCOUNT_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
ACCOUNT_ITEM_RESPONSES = NOT_FOUND_RESPONSES
