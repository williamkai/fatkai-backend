from pydantic import EmailStr, Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 認證請求 (Input)
# ==========================================


class LoginRequest(AutoSchema):
    """
    [登入請求] 用戶端發送帳號密碼進行驗證
    """

    username: str = Field(..., description="使用者帳號 (Username) 或 Email", examples=["fatkai"], min_length=3)
    password: str = Field(..., description="登入密碼", examples=["password123"], min_length=6)


class RefreshTokenInput(AutoSchema):
    """
    [換發憑證請求] 當 Access Token 過期時，使用 Refresh Token 換取新的
    """

    refresh_token: str = Field(
        ..., description="目前持有的有效 Refresh Token (長效期)", examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )


# ==========================================
#  [Response] 認證回傳 (user資料)
# ==========================================


class UserInfo(AutoSchema):
    """
    這裡定義你「登入成功後」想回傳給前端的欄位
    """

    id: int
    user_uuid: str
    username: str
    nickname: str | None = None
    role_name: str
    active_modules: list[str] = []


# ==========================================
#  [Response] 認證回傳 (Output)
# ==========================================


class Token(AutoSchema):
    """
    [登入成功回傳] 僅回傳憑證，不夾帶使用者個資
    前端拿到 Token 後，應自行呼叫 /users/me 取得使用者資料
    """

    access_token: str = Field(
        ..., description="短效期存取憑證 (Bearer Token)", examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )
    refresh_token: str = Field(..., description="長效期換發憑證", examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."])
    token_type: str = Field("bearer", description="憑證類型 (固定為 bearer)", examples=["bearer"])
    user: UserInfo = Field(..., description="登入使用者的基本資料")


# ==========================================
#  Email verification (兩階段註冊)
# ==========================================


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
