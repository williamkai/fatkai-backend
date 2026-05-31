from pydantic import EmailStr, Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import RoleName


class LoginRequest(AutoSchema):
    """
    [登入請求] 用戶端發送帳號密碼進行驗證
    """

    username: str = Field(..., description="使用者帳號 (Username)", examples=["fatkai"], min_length=3)
    password: str = Field(..., description="登入密碼", examples=["password123"], min_length=6)
    turnstile_token: str = Field(
        ...,
        min_length=1,
        description="Cloudflare Turnstile 一次性 token（由前端 widget 產生）",
        examples=["0.xxx"],
    )


class RefreshTokenInput(AutoSchema):
    """
    [換發憑證請求] 當 Access Token 過期時，使用 Refresh Token 換取新的。
    Web 可送空 JSON `{}` 或省略欄位，改由 HttpOnly Cookie；原生客戶端可於 body 帶 refresh_token。
    """

    refresh_token: str | None = Field(
        default=None,
        description="長效 Refresh Token；省略時由 Cookie（Web）補齊",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    )


class LogoutInput(AutoSchema):
    """
    [登出請求] Android 客戶端需在 body 傳入 refresh_token 以便加入黑名單；
    Web 客戶端 Cookie 自動處理，可省略 body。
    """

    refresh_token: str | None = Field(
        default=None,
        description="長效 Refresh Token（Android 必填，Web 省略由 Cookie 補齊）",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    )


class UserInfo(AutoSchema):
    """
    這裡定義你「登入成功後」想回傳給前端的欄位
    """

    username: str | None = None
    nickname: str | None = None
    gender: str | None = None
    role_name: RoleName
    active_modules: list[str] = []


class Token(AutoSchema):
    """
    [登入成功回傳] 回傳憑證與使用者基本資料
    使用者資料包含：
    - username: 使用者帳號 (第三方登入時可能為 null)
    - nickname: 顯示暱稱
    - role_name: 角色名稱 (admin / user)
    - active_modules: 啟用狀態的模組代碼列表
    前端拿到 Token 後，可自行呼叫 /users/me 取得使用者詳細資料
    """

    access_token: str = Field(
        ..., description="短效期存取憑證 (Bearer Token)", examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )
    refresh_token: str = Field(..., description="長效期換發憑證", examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."])
    token_type: str = Field("bearer", description="憑證類型 (固定為 bearer)", examples=["bearer"])
    user: UserInfo = Field(..., description="登入使用者的基本資料")


class VerifyEmailRequest(AutoSchema):
    """
    [Email 驗證] 用戶點擊驗證信後，前端把 token 送到此 API。
    """

    token: str = Field(..., description="Email 驗證 token", min_length=20)


class ResendVerificationRequest(AutoSchema):
    """
    [Email 重送] 使用者重新要求寄送驗證信（不洩漏帳號是否存在）。
    """

    email: EmailStr = Field(..., description="電子信箱")
    turnstile_token: str = Field(
        ...,
        min_length=1,
        description="Cloudflare Turnstile 一次性 token",
        examples=["0.xxx"],
    )


class GoogleLoginUrlResponse(AutoSchema):
    """
    [Google OAuth] /auth/google/login 回傳的授權 URL 與 state
    前端收到後：
    - 把 state 存進 sessionStorage（callback 時帶回來驗證）
    - window.location.href = authorization_url 跳轉 Google
    """

    authorization_url: str = Field(..., description="Google 授權頁面 URL，前端直接跳轉")
    state: str = Field(..., description="CSRF 防護用的隨機字串，前端需存在 sessionStorage")


class GoogleCallbackRequest(AutoSchema):
    """
    [Google OAuth] /auth/google/callback 前端打過來的 body
    前端從 Google redirect 的 query string 取出 code 跟 state，
    打這支 API 換取系統 JWT。
    """

    code: str = Field(..., description="Google 授權碼（從 redirect query string 取得）")
    state: str = Field(..., description="CSRF 防護用 state（從 redirect query string 取得，需與 sessionStorage 比對）")


class AndroidGoogleLoginRequest(AutoSchema):
    """
    [Android Google Sign-In] /auth/google/android 安卓端打過來的 body。
    安卓使用 Google Sign-In SDK 取得的 id_token（Google 簽發的 JWT），
    後端驗證後換取系統 JWT。
    """

    id_token: str = Field(
        ...,
        description="Google Sign-In SDK 回傳的 id_token（Google 簽發的 JWT）",
        examples=["eyJhbGciOiJSUzI1NiIsImtpZCI6Ii4uLiIsInR5cCI6IkpXVCJ9..."],
        min_length=20,
    )


# **⚠️ 警告：Schema 已異動，請確認前端 types 與解析邏輯！**
