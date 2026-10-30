from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.fitness._shared import BASE_RESPONSES
from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError, RateLimitError

# =========================================
#  Search API (查詢與列表)
# =========================================
SEARCH_SUMMARY = "查詢歷史訓練紀錄"
SEARCH_DESC = """
## 功能說明
獲取使用者的歷史訓練場次 (Session) 列表。
回傳的資料會以 `start_time` 由新到舊排序，並且**包含該場次底下的所有訓練組數與動作名稱**。

## 篩選參數說明
- **關鍵字** (`keyword`)：模糊搜尋訓練標題 (`title`) 或心得 (`note`)。
- **日期範圍**：`start_date` 與 `end_date` (格式 YYYY-MM-DD)。
- **分頁機制**：預設每頁 20 筆 (`per_page`)。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Sync API (PWA 本地鏡像增量同步)
# =========================================
SYNC_SUMMARY = "同步訓練紀錄異動（PWA 本地鏡像）"
SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的訓練場次，**包含已刪除的紀錄**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
- 每個場次連同其底下當下的 sets 一併回傳；WorkoutSet 不做逐筆獨立同步（更新場次時 sets 會整包刪除重建）。
"""
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Get API (單一查詢)
# =========================================
GET_SUMMARY = "取得單一訓練紀錄"
GET_DESC = """
## 功能說明
透過指定的 `session_id` 取得單次訓練的完整細節。
包含訓練標題、心得、時間，以及所有詳細的訓練組數 (WorkoutSet) 與對應的動作名稱。
"""
GET_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到紀錄": "找不到該訓練紀錄"}),
)


# =========================================
#  Create API (建立)
# =========================================
CREATE_SUMMARY = "新增訓練紀錄 (支援巢狀寫入)"
CREATE_DESC = """
## 功能說明
建立全新的訓練場次 (WorkoutSession)，並允許在 `sets` 陣列中**一次傳入多個訓練組數** (WorkoutSet)。

## 💡 核心魔法機制 (Auto-Fork)
前端在傳遞 `exercise_id` 時，無論該動作是來自「全域公開庫」還是使用者的「私有庫」，後端都會自動處理：
- **若為公開動作**：系統自動在背景 Fork 一份私有動作，並將紀錄綁定至新 Fork 的 ID。
- **若為私有動作**：直接綁定。
- **若已刪除**：視為不存在，不會復活已刪除的私人動作。

這確保了使用者的訓練紀錄**絕對不會**因為公開庫動作被修改或刪除而受到影響 (類似 Snapshot 概念)。

## 限制
- `sets` 最多 100 組（與 list API `per_page` max 對齊）；空陣列允許。
- `sets`陣列順序是唯一排序來源；write schema不接受`set_order`，response才回傳後端產生的1..N。
- 同一請求內各組 `client_uuid` 不可重複（422）。
- 組數 `client_uuid` 與其他場次、其他使用者或已刪除紀錄衝突時回 `409`，整筆請求回滾。
- POST與所有PATCH共用`workout_write` rate limit（預設總計30次／60秒／IP）。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(RateLimitError, description="Workout寫入次數超過共享限制")
    | doc_from_exc(
        NotFoundError,
        description="資源不存在（他人的私人動作與不存在同回 404）",
        examples={"找不到動作": "找不到該動作項目"},
    )
    | doc_from_exc(
        ConflictError,
        description="場次或組數的 client_uuid 已被其他場次／使用者使用（含已刪除紀錄）",
        examples={
            "識別碼衝突": "用戶端識別碼衝突，請重新產生後再試一次。",
            "組數識別碼衝突": "組數的用戶端識別碼衝突，請重新產生後再試一次。",
        },
    ),
)


# =========================================
#  Update API (更新)
# =========================================
UPDATE_SUMMARY = "修改訓練紀錄 (支援全量替換)"
UPDATE_DESC = """
## 功能說明
修改已建立的訓練場次資訊。

## 💡 巢狀更新策略 (Full Replace)
為了大幅降低前端串接難度，我們採用了「全量替換」策略：
1. **部分更新**：若 Body 中**不包含** `sets` 欄位，則僅更新標題、時間等主表欄位。
2. **全量替換**：若 Body 中**包含** `sets` 陣列，系統會**先刪除該場次舊有的所有組數**，再依照傳入的陣列重新建立。

寫入時同樣支援「自動 Fork 機制」，確保私有化數據不被污染。

## 欄位省略與 null
- 省略的欄位不變更。
- `title`、`note`、`end_time` 送 `null` 會清除該值；`start_time` 送 `null` 回 `422`。
- `sets` 送 `null` 視同省略（不變更組數）；送 `[]` 則清空所有組數。

## 限制
- 若提供 `sets`，最多 100 組（與 list API `per_page` max 對齊）。
- `sets`陣列順序是唯一排序來源；write schema不接受`set_order`。
- 同一請求內各組 `client_uuid` 不可重複（422）；沿用本場次原有組數的 `client_uuid` 可正常替換。
- 組數 `client_uuid` 與其他場次、其他使用者或已刪除紀錄衝突時回 `409`，整筆請求回滾（舊組數保留）。
- POST與所有PATCH共用`workout_write` rate limit（預設總計30次／60秒／IP）；更換`session_id`不會重置budget。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(RateLimitError, description="Workout寫入次數超過共享限制")
    | doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到紀錄": "找不到該訓練紀錄", "找不到動作": "找不到該動作項目"},
    )
    | doc_from_exc(
        BusinessError,
        description="時間區間無效",
        examples={"結束早於開始": "結束時間不可早於開始時間"},
    )
    | doc_from_exc(
        ConflictError,
        description="組數的 client_uuid 已被其他場次／使用者使用（含已刪除紀錄）",
        examples={"組數識別碼衝突": "組數的用戶端識別碼衝突，請重新產生後再試一次。"},
    ),
)


# =========================================
#  Delete API (刪除)
# =========================================
DELETE_SUMMARY = "刪除訓練紀錄"
DELETE_DESC = """
## 功能說明
軟刪除指定的訓練場次（設定 `deleted_at`，不會從資料庫實際移除）。

## 關聯刪除
系統會另外以應用層邏輯，將該場次底下的所有訓練組數（Sets）一併標記刪除（非資料庫 cascade），
無需前端逐一刪除。該場次仍會透過 `/sync` 端點以 `deleted_at` 非 null 的形式回傳給裝置，供本地鏡像同步刪除狀態；
Sets 本身在回傳格式中沒有獨立的 `deleted_at` 欄位，裝置收到場次已刪除時，須連同底下的 Sets 一併從本地鏡像移除。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="資源不存在", examples={"找不到紀錄": "找不到該訓練紀錄"}),
)


# =========================================
#  Filter Metadata API (過濾器選項)
# =========================================
FILTER_METADATA_SUMMARY = "獲取訓練圖表過濾器選項"
FILTER_METADATA_DESC = """
## 功能說明
獲取使用者在指定日期區間內，實際執行過的訓練元數據（Metadata）。
回傳內容包含該期間出現過的「訓練標題」、「訓練部位」以及「健身動作」清單。

## 應用場景
主要用於前端圖表的功能過濾器，確保下拉選單中的選項皆為「該時段內確實存在數據」的內容，提升使用者體驗並避免空查詢。
"""
FILTER_METADATA_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Dashboard API (圖表與聚合數據)
# =========================================
DASHBOARD_SUMMARY = "獲取訓練儀表板聚合數據"
DASHBOARD_DESC = """
## 功能說明
根據使用者自訂的過濾條件，計算並重組出用於繪製訓練儀表板（圖表與進展列表）的聚合數據。

## 為什麼是 POST？
因為過濾條件（如 `min_weight_thresholds`）包含複雜的字典結構與陣列，
透過 Request Body 傳遞比 Query Parameter 更為安全且易於解析。

## 💡 資料結構 (漸進式超負荷追蹤)
為了讓前端能直接渲染，後端已將散落的訓練組數，重組為完美的 4 層樹狀結構：
1. **部位 (Part)**：如「胸部」、「腿部」。
2. **動作 (Exercise)**：如「槓鈴臥推」、「深蹲」。
3. **單日聚合 (Daily Record)**：包含該動作當日的「最高重量」、「總容量」、「平均重量」與「有效總組數」。
4. **組數明細 (Sets)**：當日實際執行的每一組細節與 RPE。
   同日同一動作若存在多個訓練場次，仍會合併於同一個 Daily Record；
   每組會回傳 `set_id`、`session_id` 與 `session_start_time`，
   讓呼叫端可識別組數來源與使用穩定唯一鍵。
   `sets` 依 `session_start_time`、`session_id`、`set_order`、`set_id`
   升冪排列；`set_order` 僅代表該 Session 內的組數順序，
   不代表整個單日紀錄的連續順序。

## Filter 限制
- `session_titles`、`exercise_parts`、`exercise_ids`與`min_weight_thresholds`各自最多100項。
- 三個陣列會依首次出現順序去重；超過上限的唯一項目在查詢前回422。
"""
DASHBOARD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
