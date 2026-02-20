# app/api/v1/docs/workout_doc.py
from app.api.v1.docs.base_doc import NOT_FOUND_ERROR_404, PERMISSION_ERROR_403

# 共用錯誤 (找不到紀錄 或 無權限)
WORKOUT_RESPONSES = NOT_FOUND_ERROR_404 | PERMISSION_ERROR_403

# =========================================
# 查詢與列表
# =========================================
SEARCH_SUMMARY = "查詢歷史訓練紀錄"
SEARCH_DESC = """
## 功能說明
獲取使用者的歷史訓練場次 (Session) 列表，支援分頁。
回傳的資料會以 `start_time` 由新到舊排序，並且**包含該場次底下的所有訓練組數與動作名稱**。
"""

GET_SUMMARY = "取得單一訓練紀錄"
GET_DESC = """
## 功能說明
透過指定的 `session_id` 取得單次訓練的完整細節。
包含訓練標題、心得、時間，以及所有詳細的訓練組數 (WorkoutSet)。
"""

# =========================================
# 增、更新、刪操作
# =========================================
CREATE_SUMMARY = "新增訓練紀錄 (支援巢狀寫入)"
CREATE_DESC = """
## 功能說明
建立全新的訓練場次 (WorkoutSession)，並允許在 `sets` 陣列中**一次傳入多個訓練組數** (WorkoutSet)。

## 💡 核心魔法機制 (Auto-Fork)
前端在傳遞 `exercise_id` 時，無論該動作是來自「全域公開庫」還是使用者的「私有庫」，後端都會自動處理：
- 若為公開動作：系統自動在背景 Fork 一份私有動作，並將紀錄綁定至新 Fork 的 ID。
- 這確保了使用者的訓練紀錄**絕對不會**因為公開庫動作被修改或刪除而受到影響 (類似 Snapshot 概念)。
"""


UPDATE_SUMMARY = "修改訓練紀錄 (支援全量替換)"
UPDATE_DESC = """
## 功能說明
修改已建立的訓練場次資訊。

## 💡 巢狀更新策略 (Full Replace)
為了大幅降低前端串接難度，我們採用了「全量替換」策略：
- 如果 Request Body 中**包含** `sets` 陣列，系統會**刪除該場次舊有的所有組數，並依照傳入的陣列重新建立**。
- 如果 Request Body 中**不包含** `sets` 陣列 (未傳入此欄位)，則**僅更新** `title`, `note` 等主表資料，
    原有的組數保持不變。
- 寫入時同樣支援「自動 Fork 機制」，確保私有化數據不被污染。
"""


DELETE_SUMMARY = "刪除訓練紀錄"
DELETE_DESC = """
## 功能說明
徹底刪除指定的訓練場次。

## ⚠️ 關聯刪除警告 (Cascade Delete)
刪除主表 (Session) 時，系統會自動觸發資料庫的 Cascade 機制，**連帶刪除該場次底下的所有訓練組數 (Sets)**，無需逐一刪除。
"""
