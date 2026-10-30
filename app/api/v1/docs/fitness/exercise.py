from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.api.v1.docs.fitness._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError

# =========================================
#  Search API (搜尋)
# =========================================
SEARCH_SUMMARY = "搜尋健身動作庫"
SEARCH_DESC = """
## 功能說明
搜尋健身動作資料庫，支援關鍵字、範圍篩選與排序。

## 篩選參數說明
- **關鍵字** (`keyword`)：同時搜尋「動作名稱」、「訓練部位」與「動作類型」。
- **搜尋範圍** (`scope`)：
    - `all` (預設)：所有 Public Exercise，加上自己的 Private Exercise（單純聯集，不排除已 Fork 的來源）。
    - `mine`：自己的 Private Exercise（包含 Fork），加上自己建立、但尚未被自己 Fork 的 Public Exercise。
    - `smart`：自己的 Private Exercise，加上尚未被自己 Fork 的 Public Exercise，避免同一來源重複。
    - `public`：僅所有 Public Exercise（含自己建立的），不含任何 Private。
    - `unused_public`：Public Exercise 中，尚未被自己 Fork、且自己的訓練紀錄從未直接引用的項目。
- **排序** (`sort_by`)：
    - 支援 `updated_at`, `created_at`, `name`, `part`, `exercise_type` (動作類型)。
    - 預設依 `updated_at` 排序。
    - 有 `keyword` 且 `sort_by=updated_at` 時，先依相關度：
      名稱完全符合 > 開頭符合 > 包含 > 僅部位／類型符合；選擇其他欄位排序時不套用相關度。
- **自己優先** (`mine_first`)：預設 `true`；`smart` 僅將自己的 Private Exercise（包含 Fork）排在最前面，
  Public Exercise 不論建立者是誰，一律依排序參數排列。`all`／`mine` 則優先自己建立的項目；
  設為 `false` 則全部混合排序。`public`／`unused_public` 範圍不套用。

## 分頁說明
預設每頁顯示 20 筆 (`per_page`)。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Sync API (PWA 本地鏡像增量同步)
# =========================================
SYNC_SUMMARY = "同步動作庫異動（PWA 本地鏡像）"
SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的公開動作庫項目，以及自己的私人項目（含 Fork），
**包含已刪除的紀錄**（`deleted_at` 非 null），讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
- 回傳範圍是「所有 Public Exercise」加上「自己的 Private Exercise」，與 `scope=all`／`scope=mine` 的聯集相同語意。
"""
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Create API (建立)
# =========================================
CREATE_SUMMARY = "建立新動作"
CREATE_DESC = """
## 功能說明
若同名同部位的 Public Exercise 尚不存在，先建立供具 `EXERCISE_LIB` Module 的使用者共同維護的公開根項目。
接著建立或重用你自己的 Private Exercise Fork；本端點回傳的是 **Private Fork**，不是公開根項目。

## 分支機制 (Fork)
建立 Exercise，或建立 Workout Log 並引用 Public Exercise 時，系統會建立或重用該 User 的
**Private Exercise Fork**。直接 PATCH Public Exercise 是 Wiki 編輯，不會建立 Fork。

## 參數限制
- `name` (名稱) 為必填。
- 若已存在相同名稱與部位的 Public Exercise，會自動改為建立／重用你自己的 Private Fork
  並回傳 200，**不會**回傳錯誤；`ConflictError` 僅在極罕見的併發競態下才會發生。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        ConflictError,
        description="極罕見併發競態下的建立失敗",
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
        examples={"模組未開通": "您沒有 EXERCISE_LIB 模組的權限"},
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人動作與不存在同回 404）",
        examples={"找不到動作": "找不到該動作項目"},
    ),
)


# =========================================
#  Update API (更新)
# =========================================
UPDATE_SUMMARY = "修改動作資訊"
UPDATE_DESC = """
## 功能說明
Public Exercise 採 Wiki 協作模式：任何具 `EXERCISE_LIB` Module 的User都能直接修改，
系統更新 `last_editor_id`，但不會轉移 `creator_id` 或建立 Fork。

Private Exercise 只能由其owner修改；其他User無法讀取或修改。

## 欄位省略與 null
- 省略的欄位不變更。
- `name` 送 `null` 回 `422`。
- `part`、`exercise_type`、`description` 送 `null` 會清除該值。
"""

UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "您沒有 EXERCISE_LIB 模組的權限",
        },
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人動作與不存在同回 404）",
        examples={"找不到動作": "找不到該動作項目"},
    )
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
一律執行軟刪除 (Soft Delete) 並保留 tombstone，讓 PWA 增量同步能通知其他裝置移除：
1. **未被使用** (誤建)：軟刪除並釋放圖片引用。
2. **已被使用** (有訓練紀錄)：軟刪除並保留圖片引用，保護使用者的歷史紀錄不致崩潰。

只有建立者或Admin能刪除；Wiki編輯權不包含刪除權。
"""

DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={"刪除權限不足": "您無權刪除此動作"},
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人動作與不存在同回 404）",
        examples={"找不到動作": "找不到該動作項目"},
    ),
)


# =========================================
#  Patch Image API (設定代表圖片)
# =========================================
PATCH_IMAGE_SUMMARY = "設定動作代表圖片"
PATCH_IMAGE_DESC = """
## 功能說明
上傳並設定動作的代表圖片，需同時具備 `EXERCISE_LIB` 與 `FILES` Module。

## 依目標動作型態分流
- **Public Exercise（公開根項目）**：Wiki 協作模式，任何具權限的 User 都能直接設定／替換，
  與 `PATCH /v1/exercises/{id}` 修改文字欄位同一套精神。替換既有圖片時保留 FileResource ID，
  已引用同一 FileResource 的 Fork 會立即看到新圖片；同一次請求會自動把圖片指派給仍為空白
  （`image_file_id IS NULL`）的既有 Private Fork，不需要另外呼叫同步端點。
- **Private Fork（自己的私人分支）**：只能設定自己的 Fork，改成指向這次新上傳的檔案，
  不會覆寫公開根或其他 User 仍在共用的那個共享 FileResource。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到動作", examples={"不存在": "找不到該動作項目"})
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "您沒有 EXERCISE_LIB 模組的權限",
            "未開通 FILES": "您沒有 FILES 模組的權限",
            "非自己的 Fork": "只能管理自己 Fork 的代表圖片",
        },
    )
    | doc_from_exc(
        BusinessError,
        description="目標項目不符合規則",
        examples={"非公開根或 Fork": "僅能管理 Public Exercise 的代表圖片"},
    ),
)
