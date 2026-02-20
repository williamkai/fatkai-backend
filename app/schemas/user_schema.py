# app/schemas/user_schema.py
from pydantic import EmailStr, Field

from app.schemas.base import AutoSchema


class UserCreate(AutoSchema):
    """
    [註冊請求] 建立新使用者時的驗證規則
    """
    username: str = Field(
        ...,
        min_length=3,
        max_length=50,
        description="使用者帳號 (必須唯一)",
        examples=["fatkai"]
    )
    email: EmailStr = Field(
        ...,
        description="電子信箱 (必須唯一且符合格式)",
        examples=["kai@example.com"]
    )
    password: str = Field(
        ...,
        min_length=6,
        description="登入密碼 (建議長度至少 6 碼)",
        examples=["password123"]
    )


class UserUpdateAdmin(AutoSchema):
    """
    [Admin] 修改使用者狀態專用 Schema (Patch 更新)
    """
    is_active: bool | None = Field(
        None,
        description="帳號啟用狀態 (True: 正常, False: 停權/黑名單)",
        examples=[True]
    )
    role_id: int | None = Field(
        None,
        description="變更角色 ID (1: 一般會員, 2: 管理員)",
        examples=[2]
    )


class UserRead(AutoSchema):
    """
    [回傳格式] 使用者公開資訊
    """
    id: int = Field(..., description="使用者內部 ID (資料庫 Primary Key)", examples=[1])
    user_uuid: str = Field(..., description="使用者公開 UUID (用於 API 識別)", examples=["550e8400-e29b-41d4-a716-446655440000"])
    username: str | None = Field(None, description="使用者帳號", examples=["fatkai"])
    email: str = Field(..., description="電子信箱", examples=["kai@example.com"])
    is_active: bool = Field(..., description="帳號啟用狀態", examples=[True])
    role_id: int = Field(..., description="角色 ID", examples=[1])

    # 這是我們之前用 @property 加上去的扁平化欄位
    role_name: str = Field(..., description="角色名稱 (如: user, admin)", examples=["user"])
