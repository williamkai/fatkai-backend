# app/api/v1/docs/food_item_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError

# 共用基底
BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], AUTH_ERROR_401 | PERMISSION_ERROR_403
)


# ==========================================
#  Search API (搜尋)
# ==========================================
SEARCH_SUMMARY = "搜尋食物庫"
SEARCH_DESC = """
## 功能說明
搜尋食物資料庫，支援關鍵字、範圍篩選與多種排序方式。

## 篩選參數說明
- **關鍵字** (`keyword`)：同時搜尋「食物名稱」與「品牌」。
- **搜尋範圍** (`scope`)：
    - `smart` (預設)：智慧搜尋。顯示我的食物 + 公開食物 (但會自動過濾掉我已 Fork 的原始公開版，避免重複)。
    - `mine`：只搜尋我自己建立或 Fork 的食物。
    - `all`：搜尋全部 (我的 + 公開)。
- **排序** (`sort_by`)：
    - 支援 `updated_at`, `created_at`, `calories`, `protein`, `fat`, `carbohydrates`。
    - 預設依 `updated_at` 排序。

## 分頁說明
預設每頁顯示 20 筆 (`per_page`)。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# ==========================================
#  Create API (建立)
# ==========================================
CREATE_SUMMARY = "建立新食物"
CREATE_DESC = """
## 功能說明
建立一筆新的食物資料。
該食物預設為 **私有 (Private)**，僅建立者可見。

## 參數限制
- `serving_amount` (份量) 與 `total_servings` (總份數) 必須大於 0。
- 營養素 (`calories`, `protein`...) 不可為負數。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        ConflictError,
        description="建立失敗 (資料衝突)",
        examples={"食物已存在": "相同名稱與品牌的食物已存在，請勿重複建立。"},
    ),
)


# ==========================================
#  Get API (取得單一)
# ==========================================
GET_SUMMARY = "取得單一食物詳情"
GET_DESC = """
## 功能說明
透過 ID 取得單一食物的詳細營養資訊。

## 回傳欄位重點
- **前端顯示用** (`display_title`)：後端已自動組合 `品牌 + 名稱`，前端可直接顯示。
- **營養素快照**：回傳的數值皆為「每份 (serving)」的含量。
- **權限狀態**：
    - `is_public`: 是否為全域公開食物。
    - `parent_id`: 若有值，代表此食物是從另一個公開食物 Fork 出來的（修改版）。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限或私有資源限制)",
        examples={"模組未開通": "權限不足 (禁止存取)", "查看權限不足": "您無權查看此私人食物"},
    )
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到食物": "找不到該食物項目"}),
)


# ==========================================
#  Update API (更新)
# ==========================================
UPDATE_SUMMARY = "更新食物資訊"
UPDATE_DESC = """
## 功能說明
更新既有的食物資料。
注意：僅能修改**自己建立**的食物。若嘗試修改公開庫的原始食物，應先執行 Fork 操作。
"""

UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限、私有資源或非建立者)",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人食物",
            "修改權限不足": "您無權修改此食物 (非建立者)",
        },
    )
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到食物": "找不到該食物項目"}),
)


# ==========================================
#  Delete API (刪除)
# ==========================================
DELETE_SUMMARY = "刪除食物"
DELETE_DESC = """
## 功能說明
永久刪除食物資料。
僅能刪除**自己建立**的食物。
"""

DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"刪除權限不足": "您無權刪除此食物 (非建立者)"})
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到食物": "找不到該食物項目"}),
)
