from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import (
    BASE_RESPONSES,
    BUSINESS_ERROR_RESPONSES,
    CONFLICT_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)

ACCOUNT_LIST_SUMMARY = "列出所有帳戶"
ACCOUNT_LIST_DESC = """
## 功能說明
取得目前使用者的所有記帳帳戶列表（不含已封存帳戶）
包含餘額、父子階層（`parent_id` / `children` / `is_leaf`）與信用卡設定。

## 父子帳戶
- `is_leaf=false` 表示有子帳的父帳；`current_balance` 為父帳**自有餘額**（未分配池）
- `family_balance` = `current_balance` + `children_balance_sum`（本戶總額）
- 父帳與子帳**皆可**記帳／轉帳（`is_bookable=true`）
- **目標綁定**僅能選**葉子帳戶**（無子帳的平鋪帳或子帳本身；有子帳的父帳容器不可綁）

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
- 子帳 `initial_balance` 須為 `0`；從父帳撥款請另呼叫 `POST /transactions`（`transfer`），
或使用原子端點 `POST /accounts/{id}/partition`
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

修改帳戶時：`credit_card_settings` 傳 `null` 清除整組設定；傳物件則只更新有提供的欄位，
未提供的欄位維持原值，欄位明確傳 `null` 才清除該欄位。

## 重名
同一使用者下，未封存帳戶名稱不可重複。預檢發現同名回 `400`；
並行請求同時建立同名帳戶、由資料庫唯一約束攔下時回 `409`（`client_uuid` 相同的重送則冪等回傳既有帳戶）。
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
- 改名時與其他未封存帳戶同名：預檢回 `400`，並行競態由唯一約束攔下則回 `409`。
"""

ACCOUNT_DELETE_SUMMARY = "封存帳戶"
ACCOUNT_DELETE_DESC = """
## 功能說明
封存帳戶（與 `POST /{id}/close` 同一流程；建議優先使用 `/close`）。

## 規則
- 設 `deleted_at`，自列表隱藏；歷史交易保留
- 有未封存子帳 → 拒絕
- 子帳且餘額 > 0 → 自動 transfer 至母帳，再封存（不必傳 `transfer_to_account_id`）
- 頂層／平鋪資產：無 `transfer_to_account_id` → 直接封存（即使餘額 > 0）
- 頂層／平鋪資產：有 `transfer_to_account_id` 且餘額 > 0 → 餘額轉出至目標帳戶後封存
- 頂層／平鋪負債：
有 `transfer_to_account_id` 且餘額 > 0 → 僅能指定**其他負債帳戶**合併欠款（轉帳方向：目標負債 → 待封存負債）
- 頂層／平鋪負債：不可指定資產帳戶為 `transfer_to_account_id`；繳清欠款請先建立轉帳（付款帳戶 → 此帳戶）
- 封存後可建立**同名**新帳戶（新 id、新餘額起算）
"""

ACCOUNT_CLOSE_SUMMARY = "結束並封存帳戶"
ACCOUNT_CLOSE_DESC = """
## 功能說明
單一封存入口。有未封存子帳是唯一硬阻擋；其餘可結束帳戶生命週期。

## 規則
- 有未封存子帳 → 拒絕
- 子帳且餘額 > 0 → 自動 transfer 至母帳，再封存（不必傳 `transfer_to_account_id`）
- 頂層／平鋪資產：無 `transfer_to_account_id` → 直接封存（即使餘額 > 0）
- 頂層／平鋪資產：有 `transfer_to_account_id` 且餘額 > 0 → 餘額轉出至目標帳戶後封存
- 頂層／平鋪負債：
有 `transfer_to_account_id` 且餘額 > 0 → 僅能指定**其他負債帳戶**合併欠款（轉帳方向：目標負債 → 待封存負債）
- 頂層／平鋪負債：不可指定資產帳戶為 `transfer_to_account_id`；繳清欠款請先建立轉帳（付款帳戶 → 此帳戶）
- 封存後帳戶自列表隱藏，歷史交易保留
- 涉及已封存帳戶的歷史交易不可修改或刪除；須先明確呼叫重新啟用端點
"""

ACCOUNT_REACTIVATE_SUMMARY = "重新啟用已封存帳戶"
ACCOUNT_REACTIVATE_DESC = """
## 功能說明
明確重新啟用已封存帳戶，使涉及該帳戶的歷史交易可再次修改或刪除。

## 規則
- 只恢復Account本身，不自動恢復封存時soft-delete的Goal
- 子帳戶的父帳戶若仍封存，須先重新啟用父帳戶
- 子帳戶的父帳戶若綁定進行中或已完成（未刪除）的Goal，回409；須先解除父帳戶的Goal綁定
- 若已有同名active Account，回409且維持封存
- 未封存Account重複呼叫回409
"""

ACCOUNT_PARTITION_SUMMARY = "分割子帳（原子）"
ACCOUNT_PARTITION_DESC = """
## 功能說明
在指定父帳下建立子帳，可選從父帳撥款；**同一請求內一次 commit**（建子帳 + transfer）。

## 規則
- 子帳 `initial_balance` 固定為 `0`；繼承父帳類型／性質／幣別
- `allocate_amount` 省略或 `0` → 只建空子帳
- `allocate_amount > 0` → 父帳 → 子帳 transfer；餘額不足則整筆失敗、不留下子帳
- v1 不支援信用卡／貸款父子帳；不可在子帳下再建子帳
- 仍可分別呼叫 `POST /accounts/`（空子帳）與 `POST /transactions`（transfer）；UI 分割請走本端點

## 重送
本端點沒有冪等鍵。成功後以相同內容重送會因子帳同名回 400，不會重複建立子帳或重複撥款；
若不確定上一次是否成功，請重新讀取帳戶列表確認。
"""

ACCOUNT_SYNC_SUMMARY = "同步帳戶異動（PWA 本地鏡像）"
ACCOUNT_SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的帳戶，**包含已刪除的帳戶**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
- 第二頁起建議改帶上一頁最後一筆的 `updated_at`（作為 `since`）與 `id`（作為 `after_id`），
  改用 keyset 分頁；用 `page` 翻頁時，若途中有資料被更新，後面的資料可能被跳過。
- v1 Local-Only 不支援帳戶階層，回傳的 `is_leaf` / `family_balance` / `children` 等
  階層衍生欄位固定為預設值，不代表實際階層狀態；本機鏡像也不會使用這幾個欄位。
"""
ACCOUNT_SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

ACCOUNT_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
ACCOUNT_ITEM_RESPONSES = NOT_FOUND_RESPONSES
# reactivate 只會回 404／409（無 BusinessError）；同名一律 409
ACCOUNT_REACTIVATE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
ACCOUNT_WRITE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | BUSINESS_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
