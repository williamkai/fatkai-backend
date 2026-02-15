# app/schemas/auth_schema.py
from app.schemas.base import AutoSchema


class LoginRequest(AutoSchema):
    username: str
    password: str


class Token(AutoSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
