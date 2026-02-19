# app/api/v1/docs/user_doc.py
from app.api.v1.docs.base_doc import (
    make_error_response,
    PERMISSION_ERROR_403,
    NOT_FOUND_ERROR_404
)

# ==========================================
#  Register API (公開)
# ==========================================
REGISTER_SUMMARY = "[一般] 使用者註冊"

REGISTER_DESC = """
## 功能說明
開放給外部使用者的註冊接口。註冊成功後，帳號預設為啟用狀態，並賦予 `user` (一般會員) 權限。

## 限制條件
1. **Username**: 必須唯一。
2. **Email**: 必須唯一且符合格式。

## 錯誤代碼說明
- **409 Conflict**: 使用者名稱或 Email 已經被註冊。
- **500 Internal Server Error**: 系統缺少預設角色設定 (請聯繫管理員)。
"""

REGISTER_RESPONSES = {
    409: make_error_response(
        409,
        message="此 Email 已經被註冊",
        description="資源衝突 (Conflict)"
    ),
    500: make_error_response(
        500,
        message="系統錯誤：找不到預設角色設定",
        description="系統錯誤"
    )
}

# ==========================================
#  Get Users API (管理員)
# ==========================================
GET_USERS_SUMMARY = "[管理員] 取得使用者列表"

GET_USERS_DESC = """
## 功能說明
取得系統內所有註冊使用者的列表。支援分頁查詢。

## 權限限制
- **僅限超級管理員 (Superuser)**：一般使用者呼叫此接口會回傳 `403 Forbidden`。

## 參數說明
- **page**: 頁碼 (預設 1)。
- **size**: 每頁筆數 (預設 20, 最大 100)。
"""

# 管理員接口通常需要定義 403 錯誤
GET_USERS_RESPONSES = PERMISSION_ERROR_403


# ==========================================
#  Update User Status API (管理員)
# ==========================================
UPDATE_STATUS_SUMMARY = "[管理員] 修改使用者狀態"

UPDATE_STATUS_DESC = """
## 功能說明
針對特定使用者進行狀態變更。

## 可修改欄位
- **is_active**: `true` (啟用) / `false` (停用/黑名單)。若設為 `false`，該用戶將無法登入或換發 Token。
- **role_id**: 變更使用者角色權限 (例如升級為管理員)。

## 權限限制
- **僅限超級管理員 (Superuser)**。
"""

# 合併 403 (權限不足) 與 404 (找不到該用戶)
UPDATE_STATUS_RESPONSES = PERMISSION_ERROR_403 | NOT_FOUND_ERROR_404