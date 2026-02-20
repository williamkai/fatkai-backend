# app/api/v1/docs/food_doc.py
from app.api.v1.docs.base_doc import NOT_FOUND_ERROR_404

# --- Search API ---
SEARCH_SUMMARY = "搜尋食物庫"
SEARCH_DESC = """
## 功能說明
搜尋食物資料庫。

## 參數說明
- **scope**: 搜尋範圍
    - `smart`: 智慧搜尋 (自動過濾已 Fork 的公開食物，避免重複)
    - `mine`: 只搜尋我建立/Fork 的
    - `all`: 搜尋全部公開庫
"""

# --- Create API ---
CREATE_SUMMARY = "建立新食物"
CREATE_DESC = """
## 功能說明
建立一筆新的食物資料。該食物會自動連結到當前使用者的帳號。
"""

# --- Get API ---
GET_SUMMARY = "取得單一食物詳情"
GET_RESPONSES = NOT_FOUND_ERROR_404  # 引用標準 404 錯誤

# --- Update API ---
UPDATE_SUMMARY = "更新食物資訊"
UPDATE_RESPONSES = NOT_FOUND_ERROR_404

# --- Delete API ---
DELETE_SUMMARY = "刪除食物"
DELETE_RESPONSES = NOT_FOUND_ERROR_404
