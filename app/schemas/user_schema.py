from datetime import date
from typing import Literal

from pydantic import EmailStr, Field

from app.core.constants import Gender, ModuleAccessStatus, RoleName
from app.schemas.base import AutoSchema


class UserCreate(AutoSchema):
    """
    [註冊請求] 建立新使用者
    通常用於公開的註冊 API (POST /auth/register 或 POST /users/)
    """

    username: str = Field(
        ..., min_length=3, max_length=50, description="使用者帳號 (必須唯一，建議使用英數組合)", examples=["fatkai"]
    )
    email: EmailStr = Field(..., description="電子信箱", examples=["kai@example.com"])
    password: str = Field(..., min_length=6, description="登入密碼", examples=["password123"])


class UserProfileUpdate(AutoSchema):
    """
    [更新請求] 使用者修改自己的個人資料 (PATCH /users/me/profile)
    注意：這裡不包含帳號密碼修改，僅限於個資
    """

    nickname: str | None = Field(None, max_length=50, description="顯示暱稱", examples=["凱哥"])
    purpose: str | None = Field(None, max_length=500, description="使用目的/自我介紹", examples=["為了備戰健美比賽"])
    gender: Gender | None = Field(
        None,
        description=f"性別 ({', '.join([gender.value for gender in Gender])}",
        examples=[Gender.MALE.value, Gender.FEMALE.value, Gender.OTHER.value],
    )
    birthday: date | None = Field(None, description="生日 (用於計算年齡與代謝率)", examples=["1995-05-20"])
    avatar_url: str | None = Field(
        None,
        description="大頭貼連結 (通常由上傳 API 回傳 URL 後填入)",
        examples=["https://cdn.example.com/avatar/123.jpg"],
    )


class UserProfileRead(AutoSchema):
    """[子組件] 個人檔案詳情，被嵌入在 UserRead 中"""

    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="使用目的")
    gender: Gender | None = Field(None, description="性別")
    birthday: date | None = Field(None, description="生日")
    avatar_url: str | None = Field(None, description="大頭貼連結")


class UserRead(AutoSchema):
    """
    [完整回傳] GET /users/me 的主要回傳物件。
    包含帳號狀態、權限資訊與個人檔案。
    """

    user_uuid: str = Field(..., description="使用者公開 UUID")
    username: str | None = Field(None, description="使用者帳號")
    email: str = Field(..., description="電子信箱")
    is_active: bool = Field(..., description="帳號啟用狀態")
    role_name: RoleName = Field(..., description="角色名稱")
    active_modules: list[str] = Field(default_factory=list, description="已啟用的模組代碼列表")
    profile: UserProfileRead | None = Field(None, description="個人檔案")


class AvailableModuleRead(AutoSchema):
    """
    [模組回傳] 系統模組狀態 (用於模組廣場 /user/modules)
    """

    code: str = Field(..., description="模組代碼", examples=["diet_log"])
    name: str = Field(..., description="模組名稱", examples=["飲食紀錄"])
    description: str | None = Field(None, description="功能介紹")
    current_status: Literal["none"] | ModuleAccessStatus = Field(
        "none",
        description="我的申請狀態 (none: 未申請, pending: 審核中, active: 已開通, rejected: 被拒, revoked: 已撤銷)",
    )


class ModuleApplyResult(AutoSchema):
    """
    [模組申請結果] 模組申請後的結果
    包含申請狀態與詳細說明文字
    """

    status: ModuleAccessStatus = Field(..., description=f"({'/'.join(ModuleAccessStatus)})")
    detail: str = Field(..., description="詳細說明文字")
