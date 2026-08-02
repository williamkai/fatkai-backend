from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import (
    BASE_RESPONSES,
    BUSINESS_ERROR_RESPONSES,
    CONFLICT_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
    SYSTEM_RESOURCE_ERROR_RESPONSES,
)

CATEGORY_LIST_SUMMARY = "列出收支分類"
CATEGORY_LIST_DESC = """
## 功能說明
取得系統預設分類與使用者自訂分類的完整清單。可透過 `category_type` 篩選 `income` 或 `expense`。

## 階層結構
分類最多兩層：頂層分類（`parent_id=null`）與子分類（`parent_id` 指向頂層）。
回應為 **flat list**；請以 `parent_id` 組階層，**不回傳**巢狀 `children`。
"""

CATEGORY_CREATE_SUMMARY = "新增自訂分類"
CATEGORY_CREATE_DESC = """
## 功能說明
建立自訂收支分類。系統預設分類由系統初始化，使用者無法建立 `is_system=true` 的分類。

## 階層規則
- 最多兩層：若提供 `parent_id`，則建立子分類。
- 子分類的 `category_type` 必須與父層相同。
"""

CATEGORY_GET_SUMMARY = "取得單一分類"
CATEGORY_GET_DESC = "透過 `category_id` 取得分類詳細資訊（flat 格式，含 `parent_id` / `parent` 摘要）。"

CATEGORY_UPDATE_SUMMARY = "修改自訂分類"
CATEGORY_UPDATE_DESC = "僅可修改使用者自訂分類的名稱、圖示、顏色與排序。系統分類不可修改。"

CATEGORY_DELETE_SUMMARY = "刪除自訂分類"
CATEGORY_DELETE_DESC = """
刪除未被使用的自訂分類。系統分類不可刪除。

只要分類仍有子分類、Transaction 或 BudgetItem 引用，就會回傳 `409 Conflict`；
本操作不會提升子分類、把歷史 Transaction 改成未分類，或連帶刪除 BudgetItem。
"""

CATEGORY_DEFAULTS_SUMMARY = "取得系統預設分類清單（不需 FINANCE 模組權限）"
CATEGORY_DEFAULTS_DESC = """
## 功能說明
回傳全站共用的系統預設收支分類（`is_system=true`），只需要登入即可呼叫，**不需要 FINANCE 模組權限**。

## 使用情境
供尚未開通財務記帳模組、只能使用 Local-Only 本機模式的裝置，種子本機分類表時對齊伺服器的系統預設分類
（名稱、圖示、顏色、真正的伺服器 id），避免之後真的開通同步時把本機預設分類當成新分類重複回填。
"""

CATEGORY_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
CATEGORY_DEFAULTS_RESPONSES = CATEGORY_RESPONSES
CATEGORY_CREATE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | BUSINESS_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
CATEGORY_GET_RESPONSES = NOT_FOUND_RESPONSES
CATEGORY_UPDATE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | SYSTEM_RESOURCE_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
CATEGORY_DELETE_RESPONSES = cast(
    dict[int | str, dict[str, Any]],
    NOT_FOUND_RESPONSES | SYSTEM_RESOURCE_ERROR_RESPONSES | CONFLICT_ERROR_RESPONSES,
)
