from typing import Any, cast

from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError

# ==========================================
#  Search API (搜尋)
# ==========================================
SEARCH_SUMMARY = "搜尋食物庫"
SEARCH_DESC = """
## 功能說明
搜尋食物資料庫，支援關鍵字、範圍篩選與多種排序方式。

## 篩選參數說明
- **關鍵字** (`keyword`)：同時搜尋「食物名稱」、「品牌」與「廠商名稱」。
- **搜尋範圍** (`scope`)：
    - `all` (預設)：所有 Public FoodItem，加上自己的 Private FoodItem（單純聯集，不排除已 Fork 的來源）。
    - `mine`：自己的 Private FoodItem（包含 Fork），加上自己建立、但尚未被自己 Fork 的 Public FoodItem。
    - `smart`：自己的 Private FoodItem，加上尚未被自己 Fork 的 Public FoodItem，避免同一來源重複。
    - `public`：僅所有 Public FoodItem（含自己建立的），不含任何 Private。
    - `unused_public`：Public FoodItem 中，尚未被自己 Fork、且自己的飲食紀錄從未直接引用的項目，用來挖掘還沒用過的食物。
- **排序** (`sort_by`)：
    - 支援 `updated_at`, `created_at`, `calories`, `protein`, `fat`, `carbohydrates`。
    - 預設依 `updated_at` 排序。
    - 有 `keyword` 且 `sort_by=updated_at` 時，先依相關度：
      名稱完全符合 > 開頭符合 > 包含 > 僅品牌符合；選擇營養素排序時不套用相關度。
- **自己優先** (`mine_first`)：預設 `true`；`smart` 僅將自己的 Private FoodItem（包含 Fork）排在最前面，
  Public FoodItem 不論建立者是誰，一律依排序參數排列。`all`／`mine` 則優先自己建立的項目；
  設為 `false` 則全部混合排序。`public`／`unused_public` 範圍不套用。

## 分頁說明
預設每頁顯示 20 筆 (`per_page`)。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# ==========================================
#  Sync API (PWA 本地鏡像增量同步)
# ==========================================
SYNC_SUMMARY = "同步食物庫異動（PWA 本地鏡像）"
SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的公開食物庫項目，以及自己的私人項目（含 Fork），
**包含已刪除的紀錄**（`deleted_at` 非 null），讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
- 回傳範圍是「所有 Public FoodItem」加上「自己的 Private FoodItem」，與 `scope=all`／`scope=mine` 的聯集相同語意。
"""
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# ==========================================
#  Create API (建立)
# ==========================================
CREATE_SUMMARY = "建立新食物"
CREATE_DESC = """
## 功能說明
若同名同品牌的 Public FoodItem 尚不存在，先建立可供社群協作編輯的公開根項目。
接著建立或重用你自己的 Private FoodItem Fork；本端點回傳的是 **Private Fork**，不是公開根項目。
建立 DietLog 時若引用 Public FoodItem，也會建立或重用該使用者的 Private Fork，以保存歷史營養快照。

## 參數限制
- `serving_amount` (份量) 與 `total_servings` (總份數) 必須大於 0。
- 營養素 (`calories`, `protein`...) 不可為負數。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="廠商或分類不存在或已停用",
        examples={
            "廠商無法使用": "找不到指定的廠商，或該廠商已停用",
            "分類無法使用": "找不到指定的分類，或該分類已停用",
        },
    )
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
        description="權限不足 (模組權限)",
        examples={"模組未開通": "您沒有 FOOD_LIB 模組的權限"},
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人食物與不存在同回 404）",
        examples={"找不到食物": "找不到該食物項目"},
    ),
)


# ==========================================
#  Update API (更新)
# ==========================================
UPDATE_SUMMARY = "更新食物資訊"
UPDATE_DESC = """
## 功能說明
更新既有的食物資料。

## 編輯權限
- **Public FoodItem**：採 Wiki 協作模式；任何具 FOOD_LIB Module 的 User 都可直接編輯。系統記錄
  `last_editor_id`，但不轉移 `creator_id`，也不建立完整版本歷史。
- **Private FoodItem / Fork**：只限該 Fork 的 owner 編輯。
- Private Fork 由建立 FoodItem 或建立引用 Public FoodItem 的 DietLog 時自動產生；一般 User API 沒有手動 Fork endpoint。

刪除權限與編輯不同，仍只限 `creator_id`。

## 欄位省略與 null
- 省略的欄位不變更。
- `name`、`serving_amount`、`serving_unit`、`total_servings`、`calories`、`protein`、`fat`、`carbohydrates`
  與 `vendor_ids` 送 `null` 回 `422`。
- `brand`、`description`、`sodium`、`sugar`、`fiber`、`saturated_fat`、`trans_fat` 送 `null` 會清除該值。
- `vendor_ids` 省略不變、陣列整組取代、`[]` 清空；`category_id=null` 清除分類。
- `allergens=null` 表示未知，`[]` 表示已確認無過敏原；`caffeine=null` 表示未知。
"""

UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="廠商或分類不存在或已停用",
        examples={
            "廠商無法使用": "找不到指定的廠商，或該廠商已停用",
            "分類無法使用": "找不到指定的分類，或該分類已停用",
        },
    )
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限)",
        examples={"模組未開通": "您沒有 FOOD_LIB 模組的權限"},
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人食物與不存在同回 404）",
        examples={"找不到食物": "找不到該食物項目"},
    )
    | doc_from_exc(
        ConflictError,
        description="更新失敗 (資料衝突)",
        examples={"食物已存在": "相同名稱與品牌的食物已存在，請勿重複建立。"},
    ),
)


# ==========================================
#  Delete API (刪除)
# ==========================================
DELETE_SUMMARY = "刪除食物"
DELETE_DESC = """
## 刪除機制
- **一律軟刪除** (Soft Delete) 並保留 tombstone，讓 PWA 增量同步能通知其他裝置移除；
  未被 Fork 的食物同時釋放圖片引用。
- **公版食物且已被其他使用者建立 Fork**：保留圖片引用，
  source row 與既有 Fork 的 `parent_id` 血緣關係不會被移除，避免破壞他人的分支資料。
- 無論哪種刪除方式，既有飲食紀錄 (DietLog) 都不受影響，其 `food_item_id` 會自動變為 null 但紀錄本身保留。

僅能刪除**自己建立**的食物；例外：**公版根項目 (Public root)** 額外允許 **admin** 代為刪除。
"""

DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | AUTH_ERROR_401
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={"刪除權限不足": "您無權刪除此食物 (非建立者，僅限公開食物)"},
    )
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人食物與不存在同回 404）",
        examples={"找不到食物": "找不到該食物項目"},
    ),
)


# ==========================================
#  Patch Image API (設定代表圖片)
# ==========================================
PATCH_IMAGE_SUMMARY = "設定食物代表圖片"
PATCH_IMAGE_DESC = """
## 功能說明
上傳並設定食物的代表圖片，需同時具備 `FOOD_LIB` 與 `FILES` Module。

## 依目標食物型態分流
- **Public FoodItem（公開根項目）**：Wiki 協作模式，任何具權限的 User 都能直接設定／替換，
  與 `PATCH /v1/food-items/{id}` 修改文字欄位同一套精神。替換既有圖片時保留 FileResource ID，
  已引用同一 FileResource 的 Fork 會立即看到新圖片；同一次請求會自動把圖片指派給仍為空白
  （`image_file_id IS NULL`）的既有 Private Fork，不需要另外呼叫同步端點。
- **Private Fork（自己的私人分支）**：只能設定自己的 Fork，改成指向這次新上傳的檔案，
  不會覆寫公開根或其他 User 仍在共用的那個共享 FileResource。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到食物", examples={"不存在": "找不到該食物項目"})
    | doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "您沒有 FOOD_LIB 模組的權限",
            "未開通 FILES": "您沒有 FILES 模組的權限",
            "非自己的 Fork": "只能管理自己 Fork 的代表圖片",
        },
    )
    | doc_from_exc(
        BusinessError,
        description="目標項目不符合規則",
        examples={"非公開根或 Fork": "僅能管理 Public FoodItem 的代表圖片"},
    ),
)
