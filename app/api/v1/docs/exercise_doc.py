# app/api/v1/docs/exercise_doc.py
from app.api.v1.docs.base_doc import (
    AUTH_ERROR_401,
    PERMISSION_ERROR_403,
    VALIDATION_ERROR_422,
    doc_from_exc,
)
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError

# 💡 共用基底：所有 API 都綁定了 require_module("fitness")
BASE_RESPONSES = AUTH_ERROR_401 | PERMISSION_ERROR_403

# =========================================
#  Search API (搜尋)
# =========================================
SEARCH_SUMMARY = "搜尋健身動作庫"
SEARCH_DESC = """
## 功能說明
支援多維度搜尋健身動作。

## 參數說明
- **scope**: 搜尋範圍 
    - `smart`: 智慧過濾 (自動隱藏重複的公開動作)
    - `mine`: 我的 (只顯示我建立或 Fork 的)
    - `all`: 全部 (顯示系統所有公開動作)
"""
# 包含 Query 參數與分頁，會有 422 驗證錯誤
SEARCH_RESPONSES = BASE_RESPONSES | VALIDATION_ERROR_422


# =========================================
#  Create API (建立)
# =========================================
CREATE_SUMMARY = "建立新動作"
CREATE_DESC = """
## 功能說明
建立一筆新的健身動作。預設會建立為「公開」動作 (`is_public=True`)，並且自動綁定當前登入者為建立人。
"""
# 對應 ExerciseService.create_exercise 的防呆
CREATE_RESPONSES = (
    BASE_RESPONSES |
    VALIDATION_ERROR_422 |
    doc_from_exc(
        ConflictError,
        description="建立失敗 (資料衝突)",
        examples={"動作已存在": "相同名稱與部位的動作已存在，請勿重複建立。"}
    )
)


# =========================================
#  Get API (取得單一)
# =========================================
GET_SUMMARY = "取得單一動作詳情"

# 對應 ExerciseService.get_exercise_by_id 的檢查
GET_RESPONSES = (
    VALIDATION_ERROR_422 |   # Path 參數 exercise_id 驗證
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人動作"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到動作": "找不到該動作項目"}
    )
)


# =========================================
#  Update API (更新)
# =========================================
UPDATE_SUMMARY = "修改動作資訊"

# 對應 ExerciseService.update_exercise 的檢查
UPDATE_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人動作",
            "修改權限不足": "您無權修改此動作"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到動作": "找不到該動作項目"}
    )
)


# =========================================
#  Delete API (刪除)
# =========================================
DELETE_SUMMARY = "刪除動作 (軟/硬刪除)"
DELETE_DESC = """
## 智慧刪除機制
系統會自動判斷該動作是否有被使用過：
1. **未被使用** (誤建)：執行實體刪除 (Hard Delete)，釋放資料庫空間。
2. **已被使用** (有訓練紀錄)：執行軟刪除 (Soft Delete)，保護使用者的歷史紀錄不致崩潰。
"""
# 對應 ExerciseService.delete_exercise 的檢查
DELETE_RESPONSES = (
    VALIDATION_ERROR_422 |
    AUTH_ERROR_401 |
    doc_from_exc(
        AccessDeniedError,
        description="權限不足",
        examples={
            "模組未開通": "權限不足 (禁止存取)",
            "查看權限不足": "您無權查看此私人動作",
            "刪除權限不足": "您無權刪除此動作"
        }
    ) |
    doc_from_exc(
        NotFoundError,
        description="資源不存在",
        examples={"找不到動作": "找不到該動作項目"}
    )
)