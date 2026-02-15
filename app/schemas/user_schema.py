# app/schemas/user_schema.py
from pydantic import EmailStr

from app.schemas.base import AutoSchema  # 👈 引入基底


class UserCreate(AutoSchema):
    """註冊請求驗證"""
    username: str
    email: EmailStr
    password: str


class UserRead(AutoSchema):
    """回傳資料格式"""
    id: int
    username: str
    email: str
    is_active: bool

    # 這裡不需要再寫 model_config 了，已經繼承了！
