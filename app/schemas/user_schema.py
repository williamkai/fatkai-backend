# app/schemas/user_schema.py
from datetime import date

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


# =========================
#  User Profile (個人檔案)
# =========================
class UserProfileUpdate(AutoSchema):
    """[更新請求] 使用者修改自己的個資"""
    nickname: str | None = Field(None, max_length=50, description="暱稱")
    purpose: str | None = Field(None, max_length=500, description="使用目的/簡介")
    gender: str | None = Field(None, max_length=10, description="性別 (M/F/O)")
    birthday: date | None = Field(None, description="生日")
    # avatar_url 通常建議由獨立的「上傳圖片 API」處理，回傳 URL 後再 Update 進來
    avatar_url: str | None = Field(None, description="大頭貼連結")


class UserProfileRead(AutoSchema):
    """[回傳格式] 個人檔案詳情"""
    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="使用目的")
    gender: str | None = Field(None, description="性別")
    avatar_url: str | None = Field(None, description="大頭貼連結")


# =========================
#  User Module (模組狀態)
# =========================
class AvailableModuleRead(AutoSchema):
    """[回傳格式] 模組廣場 - 顯示模組資訊與我的狀態"""
    code: str = Field(..., description="模組代碼")
    name: str = Field(..., description="模組名稱")
    description: str | None = Field(None, description="功能介紹")

    # 🔥 重點：告訴使用者他目前的狀態 (none: 未申請, pending: 審核中, active: 已開通, rejected: 被拒)
    current_status: str = Field("none", description="我的申請狀態")


# =========================
#  User Read (主結構更新)
# =========================
class UserRead(AutoSchema):
    """
    [回傳格式] 使用者公開資訊 (擴充版)
    """
    id: int = Field(..., description="使用者內部 ID")
    user_uuid: str = Field(..., description="使用者公開 UUID")
    username: str | None = Field(None, description="使用者帳號")
    email: str = Field(..., description="電子信箱")
    is_active: bool = Field(..., description="帳號啟用狀態")
    role_name: str = Field(..., description="角色名稱")

    # 🔥 新增：巢狀的個人檔案，讓前端一隻 API 拿完所有資料
    profile: UserProfileRead | None = Field(None, description="詳細個人檔案")
