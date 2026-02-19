# app/schemas/auth_schema.py
from app.schemas.base import AutoSchema
from pydantic import Field

class LoginRequest(AutoSchema):
    username: str
    password: str


class Token(AutoSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshTokenInput(AutoSchema):
    """換發憑證請求"""
    refresh_token: str = Field(..., description="目前的 Refresh Token")