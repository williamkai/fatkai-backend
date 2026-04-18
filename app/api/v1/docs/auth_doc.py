# app/api/v1/docs/auth_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AuthenticationError, NotFoundError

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
LOGIN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="登入失敗 (帳號密碼錯誤或已被停用)",
        examples={"密碼錯誤": "帳號或密碼錯誤", "帳號停用": "帳號已被停用"},
    ),
)

# ==========================================
# 2. Get Me (取得當前用戶)
# ==========================================
ME_SUMMARY = "[權限] 取得當前用戶資訊"
ME_DESC = """
## 功能說明
解析 Cookie 或 Header 中的 Access Token，回傳該 Token 所屬的使用者詳細資料。

Web 若 access Cookie 已過期被移除、但 refresh Cookie 仍在，依賴層會回傳 `AUTH_TOKEN_EXPIRED`
（訊息「憑證已過期」）以利前端觸發換證。
"""

# 對應 AuthService.get_current_user 的邏輯：
# 1. Token 解析 -> "無效的憑證" (來自 TokenService)
# 2. Token 過期 -> "憑證已過期" (來自 TokenService)
# 3. 找不到人 -> "用戶不存在" (來自 AuthService)
# 4. 帳號狀態 -> "帳號已被停用" (來自 AuthService)
ME_RESPONSES = doc_from_exc(
    AuthenticationError,
    description="憑證驗證失敗或帳號狀態異常",
    examples={"憑證過期": "憑證已過期", "憑證無效": "無效的憑證", "找不到人": "用戶不存在", "帳號停用": "帳號已被停用"},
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
REFRESH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="換發失敗 (憑證過期或帳號異常)",
        examples={
            "憑證過期": "憑證已過期，請重新登入",
            "憑證無效": "無效的憑證",
            "找不到人": "用戶不存在",
            "帳號停用": "帳號已被停用",
        },
    ),
)
# ==========================================
# 4. Verify Email (驗證信箱)
# ==========================================

VERIFY_EMAIL_SUMMARY = "[一般] 驗證信箱"
VERIFY_EMAIL_DESC = """
## 功能說明
使用者點擊驗證信後，前端會把驗證 token 傳到此 API。
系統會將對應帳號標記為啟用。
"""

VERIFY_EMAIL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="驗證失敗 (token 無效/過期/已使用/已撤銷)",
        examples={
            "token 無效": "驗證 token 無效",
            "已使用": "此驗證連結已使用",
            "已失效": "此驗證連結已失效",
            "已過期": "此驗證連結已過期",
        },
    )
    | doc_from_exc(
        NotFoundError,
        description="系統設定錯誤",
        examples={"缺少設定": "系統設定錯誤：缺少 FRONTEND_URL"},
    ),
)

# ==========================================
# 5. Resend Verification Email (重送驗證信)
# ==========================================

RESEND_VERIFICATION_SUMMARY = "[一般] 重送驗證信"
RESEND_VERIFICATION_DESC = """
## 功能說明
使用者可要求重送驗證信。

系統不會洩漏信箱是否存在或是否已啟用（回傳一致訊息）。
"""

RESEND_VERIFICATION_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        NotFoundError,
        description="系統設定錯誤",
        examples={"缺少設定": "系統設定錯誤：缺少 FRONTEND_URL"},
    ),
)
