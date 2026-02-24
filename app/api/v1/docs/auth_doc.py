# app/api/v1/docs/auth_doc.py
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AuthenticationError

# ==========================================
# 1. Login (登入)
# ==========================================
LOGIN_SUMMARY = "[公開] 使用者登入"
LOGIN_DESC = """
## 功能說明
使用帳號 (Username) 與密碼 (Password) 獲取 JWT 存取憑證。
"""

# 對應 AuthService.login 的邏輯：
# 1. 驗證失敗 -> "帳號或密碼錯誤"
# 2. 帳號狀態 -> "帳號已被停用"
LOGIN_RESPONSES = (
    VALIDATION_ERROR_422 |
    doc_from_exc(
        AuthenticationError,
        description="登入失敗 (帳號密碼錯誤或已被停用)",
        examples={
            "密碼錯誤": "帳號或密碼錯誤",
            "帳號停用": "帳號已被停用"
        }
    )
)

# ==========================================
# 2. Get Me (取得當前用戶)
# ==========================================
ME_SUMMARY = "[權限] 取得當前用戶資訊"
ME_DESC = """
## 功能說明
解析 Header 中的 Bearer Token，回傳該 Token 所屬的使用者詳細資料。
"""

# 對應 AuthService.get_current_user 的邏輯：
# 1. Token 解析 -> "無效的憑證" (來自 TokenService)
# 2. Token 過期 -> "憑證已過期" (來自 TokenService)
# 3. 找不到人 -> "用戶不存在" (來自 AuthService)
# 4. 帳號狀態 -> "帳號已被停用" (來自 AuthService)
ME_RESPONSES = doc_from_exc(
    AuthenticationError,
    description="憑證驗證失敗或帳號狀態異常",
    examples={
        "憑證過期": "憑證已過期",
        "憑證無效": "無效的憑證",
        "找不到人": "用戶不存在",
        "帳號停用": "帳號已被停用"
    }
)

# ==========================================
# 3. Refresh Token (換發憑證)
# ==========================================
REFRESH_SUMMARY = "[公開] 換發憑證"
REFRESH_DESC = """
## 功能說明
使用有效的 **Refresh Token** 來換取新的 Access Token。
"""

# 對應 AuthService.refresh_token 的邏輯：
# 除了基本的驗證外，Service 裡特別檢查了用戶狀態
REFRESH_RESPONSES = (
    VALIDATION_ERROR_422 |
    doc_from_exc(
        AuthenticationError,
        description="換發失敗 (憑證過期或帳號異常)",
        examples={
            "憑證過期": "憑證已過期，請重新登入",
            "憑證無效": "無效的憑證",
            "找不到人": "用戶不存在",
            "帳號停用": "帳號已被停用"
        }
    )
)
