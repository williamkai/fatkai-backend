from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import BASE_RESPONSES, NOT_FOUND_RESPONSES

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
ACCOUNT_ITEM_RESPONSES = NOT_FOUND_RESPONSES
