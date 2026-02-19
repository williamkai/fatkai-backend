# app/schemas/user_schema.py
from pydantic import EmailStr, Field, computed_field
from app.schemas.base import AutoSchema
from app.schemas.response import PageResponseSchema, PageData

class UserCreate(AutoSchema):
    """註冊請求驗證"""
    username: str
    email: EmailStr
    password: str


class UserUpdateAdmin(AutoSchema):
    """
    [Admin] 修改使用者狀態專用 Schema
    """
    is_active: bool | None = Field(None, description="帳號啟用狀態 (True/False)")
    role_id: int | None = Field(None, description="變更角色ID")


class UserRead(AutoSchema):
    """回傳資料格式"""
    id: int
    user_uuid: str
    username: str | None
    email: str
    is_active: bool
    role_id: int

    # 🔥 [新增] 讓前端直接拿到角色名稱，不用再去查表
    @computed_field
    def role_name(self) -> str:
        # 因為 Repo 有寫 joinedload(User.role)，所以這裡可以直接讀取
        return self.role.name if self.role else "unknown"