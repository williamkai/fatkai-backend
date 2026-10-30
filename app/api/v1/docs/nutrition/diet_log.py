from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import AccessDeniedError, BusinessError, ConflictError, NotFoundError, RateLimitError

# =========================================
# 1. 查詢與列表 (Search)
# =========================================
SEARCH_SUMMARY = "搜尋飲食紀錄"
SEARCH_DESC = """
## 功能說明
取得使用者的飲食紀錄列表，支援多種篩選條件與分頁。

## 篩選參數說明
- **日期範圍**：可透過 `start_date` 與 `end_date` 鎖定特定區間（格式：`YYYY-MM-DD`）。
- **餐別篩選** (`meal_type`)：傳入對應的字串值：

  | 值 | 說明 |
  | :--- | :--- |
  | `breakfast`  | **早餐** (Breakfast) |
  | `lunch`  | **午餐** (Lunch) |
  | `dinner`  | **晚餐** (Dinner) |
  | `snack`  | **點心** (Snack) |
- **分頁機制**：預設每頁 20 筆 (`per_page`)，可透過 `page` 參數切換頁碼。

## 排序規則
- 預設依據 `record_at` (紀錄時間) **由新到舊** (DESC) 排序。
"""
SEARCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
#  Sync API (PWA 本地鏡像增量同步)
# =========================================
SYNC_SUMMARY = "同步飲食紀錄異動（PWA 本地鏡像）"
SYNC_DESC = """
## 功能說明
供 PWA 離線本地鏡像使用的增量同步端點。依 `since`（上次同步的 `updated_at` 游標）
分頁回傳這之後有異動的紀錄，**包含已刪除的紀錄**（`deleted_at` 非 null），
讓裝置能正確地把本地鏡像同步到與伺服器一致的狀態。

- `since` 省略：代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）作為初始化。
- 裝置應分頁呼叫直到某一頁筆數小於 `per_page`，代表已追上最新狀態。
"""
SYNC_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
# 2. 統計總結 (Summary)
# =========================================
SUMMARY_SUMMARY = "取得每日營養攝取統計 (分頁)"
SUMMARY_DESC = """
## 功能說明
依日期分組，計算指定區間內**每日**的營養素總攝取量。
支援分頁功能，專門用於前端 Dashboard (如每日趨勢圖、長條圖) 顯示。

## 查詢參數
- `start_date` (必填): 統計開始日 (YYYY-MM-DD)
- `end_date` (必填): 統計結束日 (YYYY-MM-DD，若查詢單日則填同一天)
- `page` (選填): 頁碼，預設為 1
- `per_page` (選填): 每頁筆數，預設為 20 (最大 100)

## 回傳結構
回傳標準的分頁格式，其中 `items` 陣列包含各日期的統計數據：
- `target_date`: 紀錄日期
- `total_calories`: 該日總熱量 (kcal)
- `total_protein`: 該日總蛋白質 (g)
- `total_fat`: 該日總脂肪 (g)
- `total_carbohydrates`: 該日總碳水 (g)
- `total_sodium`: 該日總鈉 (mg)
- `record_count`: 該日的紀錄總筆數
"""
SUMMARY_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
# 3. 新增紀錄 (Create)
# =========================================
CREATE_SUMMARY = "新增單筆紀錄"
CREATE_DESC = """
## 功能說明
紀錄一筆飲食資料。系統會自動快照 (Snapshot) 食物資訊與計算營養素。

## 參數限制
- `serving_count`: 必須大於 0。
- **餐別** (`meal_type`)：傳入對應的字串值：

  | 值 | 說明 |
  | :--- | :--- |
  | `breakfast`  | **早餐** (Breakfast) |
  | `lunch`  | **午餐** (Lunch) |
  | `dinner`  | **晚餐** (Dinner) |
  | `snack`  | **點心** (Snack) |
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到指定的食物 ID")
    | doc_from_exc(BusinessError, description="攝取份數使營養素總量超出可儲存範圍")
    | doc_from_exc(ConflictError, description="`client_uuid` 已被其他使用者占用，請重新產生"),
)

CREATE_BATCH_SUMMARY = "批量新增紀錄"
CREATE_BATCH_DESC = """
## 功能說明
一次新增多筆紀錄 (例如：整餐一起送出)。
邏輯與單筆新增相同，若其中任何一筆食物 ID 不存在，整批操作會失敗 (404)。
任何一筆的營養素總量超出可儲存範圍 (400) 或 `client_uuid` 被他人占用 (409)，整批同樣失敗、不寫入。

## 限制
- `items` 最少 1 筆、最多 100 筆（與 list API `per_page` max 對齊）。
- 本端點另有獨立 rate limit（預設 30 次／60 秒／IP）。
"""
CREATE_BATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    CREATE_RESPONSES | doc_from_exc(RateLimitError, description="批次飲食紀錄寫入次數超過限制"),
)


# =========================================
# 4. 修改與刪除 (Update / Delete)
# =========================================
UPDATE_SUMMARY = "修改紀錄內容"
UPDATE_DESC = """
## 功能說明
修改已存在的紀錄。
- 修改 `serving_count` 會**自動觸發營養素重算**。
- 修改 `meal_type` 或 `record_at` 不會影響營養素，僅改變歸檔。

## 欄位省略與 null
- 省略的欄位不變更。
- `serving_count` 送 `null` 視同省略（不變更、不重算），不會清成 0。
- `meal_type`、`record_at` 送 `null` 回 `422`。

## 限制
無法修改 `food_item_id` (更換食物)。若需更換食物，請刪除後重新建立。
"""
UPDATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權修改此紀錄"),
)

DELETE_SUMMARY = "刪除紀錄"
DELETE_DESC = """
## 功能說明
軟刪除該筆飲食紀錄（設定 `deleted_at`，不會從資料庫實際移除）；記錄仍會透過 `/sync`
端點以 `deleted_at` 非 null 的形式回傳給裝置，供本地鏡像同步刪除狀態。
統計數據 (`/summary`) 將會自動扣除該筆紀錄的數值。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到該紀錄")
    | doc_from_exc(AccessDeniedError, description="無權刪除此紀錄"),
)


# =========================================
# 單日儀表板 (Dashboard)
# =========================================
DASHBOARD_SUMMARY = "取得單日飲食儀表板"
DASHBOARD_DESC = """
## 功能說明
專為前端「單日飲食數據分析」頁面設計的聚合 API。
一次回傳當日所有飲食紀錄、營養素比例與飲食計畫目標對比數據，前端只需呼叫一次。

## 模組權限
需同時持有 `DIET_LOG` 與 `BODY_METRIC` 模組（跨 nutrition / health 聚合）。

## 回傳結構
- **meal_groups**：依餐別分組的飲食紀錄，含各餐熱量小計
- **macro_ratio**：三大營養素熱量換算比例，供圓餅圖使用
- **nutrition_target_comparison**：當日攝取與飲食計畫目標的差額對比，無可用目標資料則為 null

## 處理邏輯
1. 加總 `target_date` 當日所有飲食紀錄，依餐別分組
2. 換算三大營養素熱量比例（蛋白質 ×4、脂肪 ×9、碳水 ×4）
3. 溯及最近一筆身體數據，優先取得已儲存的計畫熱量目標；缺少時退回 TDEE
4. 依使用者設定的營養素比例，將每日熱量目標換算為蛋白質、脂肪與碳水目標
5. 比較當日實際攝取與飲食計畫目標
"""
DASHBOARD_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)


# =========================================
# 6. 飲食分析 (Analytics)
# =========================================
ANALYTICS_SUMMARY = "取得飲食分析報告"
ANALYTICS_DESC = """
## 功能說明
查詢指定區間內的飲食習慣分析，一次回傳每日明細、整段區間平均與月份彙總，不分頁。
適合用於長期趨勢圖、月報表或習慣回顧。

## 查詢參數
- `start_date`（必填）：起始日，格式 `YYYY-MM-DD`（含）
- `end_date`（必填）：結束日，格式 `YYYY-MM-DD`（含），不可早於 `start_date`
- 查詢區間上限為 **365 個曆日**，超過將回傳 422

## 回傳結構

### `meta` — 區間覆蓋率摘要
| 欄位 | 說明 |
| :--- | :--- |
| `calendar_day_count` | 查詢區間的總曆日數（含首尾） |
| `logged_day_count` | 至少有 1 筆紀錄的曆日數 |
| `log_coverage_ratio` | `logged_day_count / calendar_day_count`；無曆日時為 `null` |

### `daily` — 每日明細
每個元素代表一個有紀錄的曆日，包含當日 `total_calories`、`total_protein`、`total_fat`、
`total_carbohydrates`、`total_sodium`。**無紀錄的日期不會出現在陣列中。**

### `stats` — 整段區間平均
以「有紀錄日」為分母計算的各營養素平均值。
區間內完全沒有紀錄時，所有欄位均為 `null`。

### `by_month` — 月份彙總
僅包含有紀錄的曆月，每個元素結構與 `meta` 相同（含月份的覆蓋率），
並附上該月有紀錄日的各營養素平均值。
跨月邊界時，`calendar_day_count` 只計算落在查詢區間內的天數。
"""
ANALYTICS_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)
