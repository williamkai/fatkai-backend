import re

from pydantic import Field, field_validator

from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_LENGTH, EMAIL_VERIFICATION_TOKEN_PATTERN
from app.shared.base_schema import AutoSchema
from app.shared.constants import Gender, RoleName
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

    id: int = Field(..., description="使用者 ID")
    user_uuid: str = Field(..., description="使用者公開唯一識別碼 (UUID)")
    username: str | None = Field(None, description="使用者帳號")
    nickname: str | None = Field(None, description="暱稱")
    gender: Gender | None = Field(None, description="性別 (M/F/O)")
    role_name: RoleName = Field(..., description="角色代碼")
    active_modules: list[str] = Field(default_factory=list, description="目前已開通的模組代碼")


class AuthSessionRead(AutoSchema):
    """登入或換證成功後的 Web Session 資訊；JWT 僅存在 HttpOnly Cookie。"""

    user: UserInfo


class CompleteRegistrationRequest(AutoSchema):
    """[完成註冊] 使用者點擊驗證信後，在同一頁設定密碼；前端把 token 與密碼一起送到此 API。

    驗證信只證明「信箱主人點了連結」，因此密碼必須在這一步由本人設定，不可在註冊時由發起人預先決定。"""

    token: str = Field(
        ...,
        description="43字元base64url Email驗證token",
        min_length=EMAIL_VERIFICATION_TOKEN_LENGTH,
        max_length=EMAIL_VERIFICATION_TOKEN_LENGTH,
        pattern=EMAIL_VERIFICATION_TOKEN_PATTERN,
    )
    password: BcryptPassword = Field(
        ...,
        min_length=8,
        description="登入密碼（至少8碼，需含大小寫字母與數字，UTF-8編碼最多72 bytes）",
        examples=["Secret123"],
    )

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v):
            raise ValueError("密碼必須包含至少一個大寫字母")
        if not re.search(r"[a-z]", v):
            raise ValueError("密碼必須包含至少一個小寫字母")
        if not re.search(r"\d", v):
            raise ValueError("密碼必須包含至少一個數字")
        return v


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
