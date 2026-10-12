from pydantic import Field

from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_LENGTH, EMAIL_VERIFICATION_TOKEN_PATTERN
from app.shared.base_schema import AutoSchema
from app.shared.constants import RoleName
from app.shared.types import BcryptPassword, NormalizedEmail, TurnstileToken


class LoginRequest(AutoSchema):
    """[登入請求] 用戶端發送帳號密碼進行驗證。"""

    username: str = Field(..., description="使用者帳號 (Username)", examples=["fatkai"], min_length=3, max_length=50)
    password: BcryptPassword = Field(
        ...,
        description="登入密碼（UTF-8編碼最多72 bytes）",
        examples=["password123"],
        min_length=6,
    )
    turnstile_token: TurnstileToken = Field(
        ...,
        min_length=1,
        description="Cloudflare Turnstile 一次性 token（由前端 widget 產生）",
        examples=["0.xxx"],
    )


class UserInfo(AutoSchema):
    """登入後可安全回傳給前端的使用者資料。"""

    id: int
    user_uuid: str
    username: str | None = None
    nickname: str | None = None
    gender: str | None = None
    role_name: RoleName
    active_modules: list[str] = []


class AuthSessionRead(AutoSchema):
    """登入或換證成功後的 Web Session 資訊；JWT 僅存在 HttpOnly Cookie。"""

    user: UserInfo


class VerifyEmailRequest(AutoSchema):
    """[Email 驗證] 用戶點擊驗證信後，前端把 token 送到此 API。"""

    token: str = Field(
        ...,
        description="43字元base64url Email驗證token",
        min_length=EMAIL_VERIFICATION_TOKEN_LENGTH,
        max_length=EMAIL_VERIFICATION_TOKEN_LENGTH,
        pattern=EMAIL_VERIFICATION_TOKEN_PATTERN,
    )


class ResendVerificationRequest(AutoSchema):
    """[Email 重送] 使用者重新要求寄送驗證信（不洩漏帳號是否存在）。"""

    email: NormalizedEmail = Field(..., description="電子信箱")
    turnstile_token: TurnstileToken = Field(
        ...,
        min_length=1,
        description="Cloudflare Turnstile 一次性 token",
        examples=["0.xxx"],
    )


class GoogleLoginUrlResponse(AutoSchema):
    """[Google OAuth] 授權 URL 與 state。"""

    authorization_url: str = Field(..., description="Google 授權頁面 URL，前端直接跳轉")
    state: str = Field(..., description="CSRF 防護用的隨機字串，前端需存在 sessionStorage")


class GoogleCallbackRequest(AutoSchema):
    """[Google OAuth] 前端 callback 送回的授權碼與 state。"""

    code: str = Field(..., min_length=1, max_length=512, description="Google 授權碼（從 redirect query string 取得）")
    state: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="CSRF 防護用 state（從 redirect query string 取得，需與 sessionStorage 比對）",
    )
