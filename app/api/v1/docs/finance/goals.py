from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import BASE_RESPONSES, NOT_FOUND_RESPONSES

GOAL_LIST_SUMMARY = "列出財務目標"
GOAL_LIST_DESC = "列出使用者的財務目標，可依 `status` 篩選 (`active` / `completed` / `archived`)。"

GOAL_CREATE_SUMMARY = "新增財務目標"
GOAL_CREATE_DESC = """
## 功能說明
建立儲蓄目標。`current_amount` 初始為 0，由關聯交易自動累計。
達成 `target_amount` 時系統自動將狀態更新為 `completed`。
"""

GOAL_GET_SUMMARY = "取得單一財務目標"
GOAL_GET_DESC = "透過 `goal_id` 取得財務目標詳細資訊與達成進度。"

GOAL_UPDATE_SUMMARY = "修改財務目標"
GOAL_UPDATE_DESC = """
## 功能說明
修改目標名稱、金額、日期或狀態。

`current_amount` 由系統維護，不可透過此 API 修改。
若需手動調整，請建立一筆關聯此目標的 `adjustment_add` 或 `adjustment_sub` 交易。
"""

GOAL_PROGRESS_SUMMARY = "手動更新目標進度"
GOAL_PROGRESS_DESC = """
直接設定目標的 `current_amount`，不影響任何帳戶餘額。
僅適用於**無綁定帳戶**的虛擬儲蓄目標（同帳戶預留款）。
若目標已綁定帳戶，此端點會回傳錯誤。
"""

GOAL_DELETE_SUMMARY = "刪除財務目標"
GOAL_DELETE_DESC = "軟刪除財務目標。已關聯此目標的歷史交易 `goal_id` 欄位仍保留紀錄。"

GOAL_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
GOAL_ITEM_RESPONSES = NOT_FOUND_RESPONSES
