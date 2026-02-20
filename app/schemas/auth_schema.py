# app/schemas/auth_schema.py
from pydantic import Field

from app.schemas.base import AutoSchema
from app.schemas.user_schema import UserRead


class LoginRequest(AutoSchema):
    """
    [登入請求] 帳號密碼登入
    """
    username: str = Field(
        ...,
        description="使用者帳號 (Username)",
        examples=["fatkai"]
    )
    password: str = Field(
        ...,
        description="登入密碼",
        examples=["password123"]
    )


class Token(AutoSchema):
    """
    [回傳格式] 登入成功憑證與使用者資訊
    """
    access_token: str = Field(
        ...,
        description="短效期存取憑證 (Bearer Token)，用於後續呼叫 API",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )
    refresh_token: str = Field(
        ...,
        description="長效期換發憑證，用於當 access_token 過期時重新換發",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )
    token_type: str = Field(
        "bearer",
        description="憑證類型 (固定為 bearer)",
        examples=["bearer"]
    )
    user: UserRead = Field(
        ...,
        description="當前登入使用者的詳細資訊 (前端可直接存入狀態管理)"
    )


class RefreshTokenInput(AutoSchema):
    """
    [換發憑證請求] 使用舊有 Refresh Token 取得全新憑證
    """
    refresh_token: str = Field(
        ...,
        description="目前持有的未過期 Refresh Token",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."]
    )
