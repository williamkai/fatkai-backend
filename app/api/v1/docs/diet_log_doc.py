# app/api/v1/docs/diet_log_doc.py
from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, NotFoundError

# 共用基底
BASE_RESPONSES = AUTH_ERROR_401 | PERMISSION_ERROR_403

# =========================================
# 1. 查詢與列表 (Search)
# =========================================
SEARCH_SUMMARY = "搜尋飲食紀錄"
SEARCH_DESC = """
## 功能說明
取得使用者的飲食紀錄列表，支援多種篩選條件與分頁。

## 篩選參數說明
- **日期範圍**：可透過 `start_date` 與 `end_date` 鎖定特定區間（格式：`YYYY-MM-DD`）。
- **餐別篩選** (`meal_type`)：傳入對應的整數代碼：

  | 代碼 | 說明 |
  | :--- | :--- |
  | `1`  | **早餐** (Breakfast) |
  | `2`  | **午餐** (Lunch) |
  | `3`  | **晚餐** (Dinner) |
  | `4`  | **點心** (Snack) |
- **分頁機制**：預設每頁 20 筆 (`per_page`)，可透過 `page` 參數切換頁碼。

## 排序規則
- 預設依據 `record_at` (紀錄時間) **由新到舊** (DESC) 排序。
"""
SEARCH_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


# =========================================
# 2. 統計總結 (Summary)
# =========================================
SUMMARY_SUMMARY = "取得營養攝取統計"
SUMMARY_DESC = """
## 功能說明
計算指定日期區間內的**營養素總攝取量**。
專門用於前端 Dashboard (圓餅圖、長條圖) 顯示。

## 必填參數
- `start_date`: 開始日期
- `end_date`: 結束日期 (若要查詢單日，起始與結束填同一天即可)

## 回傳數值
- 總熱量 (kcal)
- 三大營養素 (Pro, Fat, Carbs)
- 總鈉含量 (Sodium)
- 該區間的紀錄總筆數
"""
SUMMARY_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


# =========================================
# 3. 新增紀錄 (Create)
# =========================================
CREATE_SUMMARY = "新增單筆紀錄"
CREATE_DESC = """
## 功能說明
紀錄一筆飲食資料。系統會自動快照 (Snapshot) 食物資訊與計算營養素。

## 參數限制
- `serving_count`: 必須大於 0。
- **餐別** (`meal_type`)：傳入對應的整數代碼：

  | 代碼 | 說明 |
  | :--- | :--- |
  | `1`  | **早餐** (Breakfast) |
  | `2`  | **午餐** (Lunch) |
  | `3`  | **晚餐** (Dinner) |
  | `4`  | **點心** (Snack) |
"""
CREATE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(NotFoundError, description="找不到指定的食物 ID")
)

CREATE_BATCH_SUMMARY = "批量新增紀錄"
CREATE_BATCH_DESC = """
## 功能說明
一次新增多筆紀錄 (例如：整餐一起送出)。
邏輯與單筆新增相同，若其中任何一筆食物 ID 不存在，整批操作會失敗 (404)。
"""
CREATE_BATCH_RESPONSES = CREATE_RESPONSES


# =========================================
# 4. 修改與刪除 (Update / Delete)
# =========================================
UPDATE_SUMMARY = "修改紀錄內容"
UPDATE_DESC = """
## 功能說明
修改已存在的紀錄。
- 修改 `serving_count` 會**自動觸發營養素重算**。
- 修改 `meal_type` 或 `record_at` 不會影響營養素，僅改變歸檔。

## 限制
無法修改 `food_item_id` (更換食物)。若需更換食物，請刪除後重新建立。
"""
UPDATE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(NotFoundError, description="找不到該紀錄") |
    doc_from_exc(AccessDeniedError, description="無權修改此紀錄")
)

DELETE_SUMMARY = "刪除紀錄"
DELETE_DESC = """
## 功能說明
永久刪除該筆飲食紀錄，刪除後無法復原。
統計數據 (`/summary`) 將會自動扣除該筆紀錄的數值。
"""
DELETE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(NotFoundError, description="找不到該紀錄") |
    doc_from_exc(AccessDeniedError, description="無權刪除此紀錄")
)
