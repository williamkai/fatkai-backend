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


class UserInfo(AutoSchema):
    """
    這裡定義你「登入成功後」想回傳給前端的欄位
    """

    username: str | None = None
    nickname: str | None = None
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


# **⚠️ 警告：Schema 已異動，請確認前端 types 與解析邏輯！**
