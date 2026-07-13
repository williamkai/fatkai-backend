# app/api/v1/docs/auth_doc.py
from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions.types import AuthenticationError, ExternalServiceError, LogoutRevocationError, NotFoundError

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
# 3.5 Logout (登出)
# ==========================================
LOGOUT_SUMMARY = "[公開] 使用者登出"
LOGOUT_DESC = """
## 功能說明
將 access / refresh token 的 JTI 加入 Redis 黑名單使其立即失效；**撤銷成功後**才清除 httpOnly Cookie。

**不需要有效 token**：過期或無效的 token 解碼失敗則略過，不阻擋登出。

**撤銷失敗**：Redis 寫入失敗（含短重試後仍失敗）回 503，Cookie **不會**被清除，客戶端應提示重試。

## 憑證來源
- **Web**：從 Cookie 讀取 `access_token` / `refresh_token`；登出成功後清除 Cookie
- **Android**：可從 `Authorization: Bearer` 讀取 access token；`refresh_token` 建議放在 body（見 `LogoutInput`）
"""

LOGOUT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        LogoutRevocationError,
        description="撤銷失敗，Cookie 不會被清除",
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

# ==========================================
# 6. Google OAuth Login（取得授權 URL）
# ==========================================
GOOGLE_LOGIN_SUMMARY = "[公開] 取得 Google OAuth 授權網址"
GOOGLE_LOGIN_DESC = """
## 功能說明
回傳 Google 授權頁面 URL 與 CSRF state。

## 前端使用方式
1. 呼叫此 API 取得 `authorization_url` 與 `state`
2. 將 `state` 存入 `sessionStorage`
3. `window.location.href = authorization_url` 跳轉 Google 授權頁
4. Google 授權完成後會 redirect 到前端 ` /auth/google/callback?code=xxx&state=xxx`
5. 前端驗證 `state` 一致後，呼叫 `/auth/google/callback` 換取 JWT
"""

GOOGLE_LOGIN_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    doc_from_exc(
        ExternalServiceError,
        description="Google OAuth 尚未設定",
        examples={"缺少 client_id": "Google OAuth 尚未設定"},
    ),
)

# ==========================================
# 7. Google OAuth Callback（換取 JWT）
# ==========================================
GOOGLE_CALLBACK_SUMMARY = "[公開] Google OAuth Callback — 換取系統 JWT"
GOOGLE_CALLBACK_DESC = """
## 功能說明
前端從 Google redirect query string 取得 `code` 與 `state` 後，呼叫此 API 換取系統 JWT。

## 前端使用方式
```
POST /v1/auth/google/callback
{
  "code": "來自 Google redirect 的 code",
  "state": "來自 Google redirect 的 state（需與 sessionStorage 比對）"
}
```

## 回傳
與一般登入相同，同時設定 httpOnly Cookie（Web）並回傳 JSON（App）。
"""

GOOGLE_CALLBACK_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="OAuth 驗證失敗",
        examples={
            "state 無效": "OAuth state 無效或已過期，請重新登入",
            "Email 未驗證": "Google 帳號的 Email 尚未驗證",
        },
    )
    | doc_from_exc(
        ExternalServiceError,
        description="Google 外部 API 請求失敗",
        examples={
            "token exchange": "Google token exchange 失敗: ...",
            "userinfo 請求": "Google userinfo 請求失敗: ...",
            "userinfo 非 200": "無法取得 Google 使用者資訊: ...",
        },
    ),
)

# ==========================================
# 8. Android Google Sign-In（id_token 換系統 JWT）
# ==========================================
GOOGLE_ANDROID_SUMMARY = "[公開] Android Google Sign-In — id_token 換系統 JWT"
GOOGLE_ANDROID_DESC = """
## 功能說明
安卓應用使用 Google Sign-In SDK 取得 `id_token` 後，呼叫此 API 換取系統 JWT。

## 安卓端使用方式
```
POST /v1/auth/google/android
Authorization: Bearer <目前的 access_token>（若已登入可帶，否則省略）
{
  "id_token": "Google Sign-In SDK 回傳的 id_token"
}
```

## 後端驗證流程
1. 呼叫 Google tokeninfo endpoint 驗證 id_token 真實性
2. 確認 `aud` 為已設定的 Android client_id
3. 確認 `email_verified` 為 true
4. 執行 find-or-create user（同 Google OAuth 流程）
5. 回傳系統 JWT（JSON body，不設 Cookie）

## 換證
使用與 Web 相同的 `POST /auth/refresh`，在 body 帶 `refresh_token` 即可。
"""

GOOGLE_ANDROID_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    VALIDATION_ERROR_422
    | doc_from_exc(
        AuthenticationError,
        description="id_token 驗證失敗",
        examples={
            "id_token 無效": "無效的 Google id_token",
            "audience 不符": "id_token 的 audience 不符，請確認 Android 端使用 Web Client ID",
            "Email 未驗證": "Google 帳號的 Email 尚未驗證",
        },
    )
    | doc_from_exc(
        ExternalServiceError,
        description="Google 外部 API 請求失敗",
        examples={
            "缺少 client_id": "Google OAuth 尚未設定（缺少 client_id）",
            "tokeninfo 請求": "Google tokeninfo 請求失敗: ...",
        },
    ),
)
