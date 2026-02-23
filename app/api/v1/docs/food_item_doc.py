# app/api/v1/docs/food_item_doc.py
from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError

# 💡 共用基底：因為 Router 層級綁定了 require_module，所有 API 都有 401 與模組 403
BASE_RESPONSES = AUTH_ERROR_401 | PERMISSION_ERROR_403


# ==========================================
#  Search API (搜尋)
# ==========================================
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

# Query 參數有用到分頁與字串，所以會有 422 驗證錯誤
SEARCH_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


# ==========================================
#  Create API (建立)
# ==========================================
CREATE_SUMMARY = "建立新食物"
CREATE_DESC = """
## 功能說明
建立一筆新的食物資料。該食物會自動連結到當前使用者的帳號。
"""

# 對應 FoodItemService.create_food 邏輯
CREATE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(
        ConflictError,
        description="建立失敗 (資料衝突)",
        examples={
            "食物已存在": "相同名稱與品牌的食物已存在，請勿重複建立。"
        }
    )
)


# ==========================================
#  Get API (取得單一)
# ==========================================
GET_SUMMARY = "取得單一食物詳情"

# 對應 FoodItemService.get_food_by_id 邏輯
GET_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限或私有資源限制)",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人食物"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={
            "找不到食物": "找不到該食物項目"
        }
    )
)


# ==========================================
#  Update API (更新)
# ==========================================
UPDATE_SUMMARY = "更新食物資訊"

# 對應 FoodItemService.update_food 邏輯
UPDATE_RESPONSES = (
    AUTH_ERROR_401 |
    VALIDATION_ERROR_422 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限、私有資源或非建立者)",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人食物",
            "修改權限不足": "您無權修改此食物"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={
            "找不到食物": "找不到該食物項目"
        }
    )
)


# ==========================================
#  Delete API (刪除)
# ==========================================
DELETE_SUMMARY = "刪除食物"

# 對應 FoodItemService.delete_food 邏輯
DELETE_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足 (模組權限、私有資源或非建立者)",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人食物",
            "刪除權限不足": "您無權刪除此食物"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={
            "找不到食物": "找不到該食物項目"
        }
    )
)