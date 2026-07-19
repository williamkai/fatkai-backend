from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.api.v1.docs.fitness._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError

# =========================================
#  Search API (搜尋)
# =========================================
SEARCH_SUMMARY = "搜尋健身動作庫"
SEARCH_DESC = """
## 功能說明
搜尋健身動作資料庫，支援關鍵字、範圍篩選與排序。

## 篩選參數說明
- **關鍵字** (`keyword`)：同時搜尋「動作名稱」與「訓練部位」。
- **搜尋範圍** (`scope`)：
    - `all` (預設)：搜尋所有 Public Exercise。
    - `mine`：只搜尋自己的 Private Exercise（包含 Fork）。
    - `smart`：顯示自己的 Private Exercise，加上尚未 Fork 的 Public Exercise，避免同一來源重複。
- **排序** (`sort_by`)：
    - 支援 `updated_at`, `created_at`, `name`, `part`, `exercise_type` (動作類型)。
    - 預設依 `updated_at` 排序。

## 分頁說明
預設每頁顯示 20 筆 (`per_page`)。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Create API (建立)
# =========================================
CREATE_SUMMARY = "建立新動作"
CREATE_DESC = """
## 功能說明
建立一筆新的健身動作。
預設為 **公開 (Public)**，所有使用者皆可見，旨在建立共享動作庫。

## 分支機制 (Fork)
若使用者需要針對公開動作進行客製化（例如修改名稱、備註），系統會在「加入訓練」或「修改」時自動建立一個
**私有 (Private)** 的分支版本。

## 參數限制
- `name` (名稱) 為必填。
- 相同名稱與部位的動作不可重複建立。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        ConflictError,
        description="建立失敗 (資料衝突)",
        examples={"動作已存在": "相同名稱與部位的動作已存在，請勿重複建立。"},
    ),
)


# =========================================
#  Get API (取得單一)
# =========================================
GET_SUMMARY = "取得單一動作詳情"
GET_DESC = """
## 功能說明
透過 ID 取得單一動作的詳細資訊。

## 回傳欄位重點
- **權限與來源**：
    - `is_public`: 是否為全域公開動作。
    - `parent_id`: 若有值，代表此動作是從另一個公開動作 Fork 出來的 (修改版)。
    - `creator_id`: 建立者 ID。
"""

GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={"模組未開通": "權限不足 (禁止存取)", "查看權限不足": "您無權查看此私人動作"},
    )
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到動作": "找不到該動作項目"}),
)


# =========================================
#  Update API (更新)
# =========================================
UPDATE_SUMMARY = "修改動作資訊"
UPDATE_DESC = """
## 功能說明
更新既有的動作資料。
注意：僅能修改**自己建立**的動作。若嘗試修改公開庫的原始動作，應先執行 Fork 操作。
"""

UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人動作",
            "修改權限不足": "您無權修改此動作 (非建立者)",
        },
    )
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到動作": "找不到該動作項目"})
    | doc_from_exc(
        ConflictError,
        description="更新失敗 (資料衝突)",
        examples={"動作已存在": "相同名稱與部位的動作已存在，請勿重複建立。"},
    ),
)


# =========================================
#  Delete API (刪除)
# =========================================
DELETE_SUMMARY = "刪除動作"
DELETE_DESC = """
## 智慧刪除機制
系統會自動判斷該動作是否有被使用過：
1. **未被使用** (誤建)：執行實體刪除 (Hard Delete)，釋放資料庫空間。
2. **已被使用** (有訓練紀錄)：執行軟刪除 (Soft Delete)，保護使用者的歷史紀錄不致崩潰。

僅能刪除**自己建立**的動作。
"""

DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(AccessDeniedError, description="權限不足", examples={"刪除權限不足": "您無權刪除此動作 (非建立者)"})
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到動作": "找不到該動作項目"}),
)
