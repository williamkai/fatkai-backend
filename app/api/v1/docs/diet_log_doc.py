# app/api/v1/docs/diet_log_doc.py
from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, NotFoundError

# 💡 共用基底：所有 API 都綁定了 require_module("diet_log")
BASE_RESPONSES = AUTH_ERROR_401 | PERMISSION_ERROR_403


# =========================================
# 查詢與列表
# =========================================
SEARCH_SUMMARY = "查詢飲食紀錄列表"
SEARCH_DESC = """
## 功能說明
取得特定日期範圍內的飲食紀錄清單，支援分頁。
通常用於「歷史紀錄回顧」或「週報表」的列表展示。

## 排序規則
預設依據 `record_at` (紀錄時間) 由新到舊排序。
"""
SEARCH_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


SUMMARY_SUMMARY = "取得當日營養總結"
SUMMARY_DESC = """
## 功能說明
獲取特定日期的**總熱量**與**巨量營養素**加總。
這是專門為前端首頁 Dashboard (圓餅圖、長條圖、進度條) 設計的輕量化接口。

## 回傳內容
包含當日的總卡路里、總蛋白質、總脂肪、總碳水、總鈉，以及當日紀錄的筆數 (`record_count`)。
"""
SUMMARY_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


# =========================================
# 增刪改操作
# =========================================
CREATE_SUMMARY = "新增飲食紀錄"
CREATE_DESC = """
## 功能說明
使用者紀錄吃下的食物與份數。系統會在背景自動處理營養素計算與快照。

## 💡 核心機制說明
- **營養素自動計算**：系統會根據傳入的 `serving_count` (份數)，自動乘以食物庫的營養素。
- **資料快照** (Snapshot)：寫入當下會複製食物的名稱、品牌與單位。未來原始食物被修改也不影響。
"""
# Create 會呼叫 fork_food，若指定的食物不存在會報 404
CREATE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到食物": "找不到該食物項目"}
    )
)


CREATE_BATCH_SUMMARY = "批量新增飲食紀錄"
CREATE_BATCH_DESC = """
## 功能說明
一次上傳多筆飲食紀錄（適用於購物籃/暫存籃整批送出）。

## 💡 執行邏輯
後端會遍歷陣列，逐一執行與單筆新增相同的核心邏輯（包含營養素自動計算與食物快照 Fork）。

## ⚠️ 錯誤處理
若陣列中包含不存在或無權限存取的食物 ID，整批操作將被阻擋並返回 404 錯誤。
"""
# 錯誤情境與單筆新增完全相同
CREATE_BATCH_RESPONSES = CREATE_RESPONSES



UPDATE_SUMMARY = "修改飲食紀錄"
UPDATE_DESC = """
## 功能說明
修改已建立的飲食紀錄。僅允許修改 `serving_count` (份數)、`meal_type` (餐別) 與 `record_at` (時間)。

## ⚠️ 觸發重算機制
- 如果更新了 `serving_count`：系統會自動根據新的份數，**重新計算**所有的總熱量與營養素。
- **限制**：無法修改 `food_item_id`。若想換食物，請在前端執行「刪除舊紀錄、建立新紀錄」。
"""
# 對應 DietLogService.update_log 的檢查
UPDATE_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "修改權限不足": "無權修改此紀錄"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到紀錄": "找不到該飲食紀錄"}
    )
)


DELETE_SUMMARY = "刪除飲食紀錄"
DELETE_DESC = """
## 功能說明
徹底刪除單筆飲食紀錄。
此操作會連帶影響該日的 Dashboard 總和數據，刪除後前端應重新請求 `/summary` 接口。
"""
# 對應 DietLogService.delete_log 的檢查
DELETE_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "刪除權限不足": "無權刪除此紀錄"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到紀錄": "找不到該飲食紀錄"}
    )
)