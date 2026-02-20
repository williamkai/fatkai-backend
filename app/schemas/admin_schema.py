# app/schemas/admin_schema.py
from datetime import datetime

from pydantic import Field

from app.schemas.base import AutoSchema


# =========================
#  巢狀顯示用的子 Schema
# =========================
class UserProfileSimple(AutoSchema):
    """[Admin] 內嵌在使用者列表中的簡略個資"""
    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="申請用途")
    gender: str | None = Field(None, description="性別")
    avatar_url: str | None = Field(None, description="頭像連結")


class UserModuleAccessSimple(AutoSchema):
    """[Admin] 內嵌在使用者列表中的權限狀態"""
    module_code: str = Field(..., description="模組代碼")
    module_name: str = Field(..., description="模組名稱")
    status: str = Field(..., description="狀態 (active/pending/rejected)")


# =========================
#  User Admin Read (核心)
# =========================
class UserReadAdmin(AutoSchema):
    """
    [Admin 回傳格式] 完整的使用者資訊 (包含 Profile 與 權限)
    """
    id: int = Field(..., description="User ID")
    user_uuid: str = Field(..., description="UUID")
    username: str | None = Field(None, description="帳號")
    email: str = Field(..., description="信箱")
    is_active: bool = Field(..., description="啟用狀態")
    created_at: datetime = Field(..., description="註冊時間")  # Admin 需要知道這人何時來的

    # 角色資訊
    role_id: int = Field(..., description="角色 ID")
    role_name: str = Field(..., description="角色名稱")

    # 🔥 巢狀資料：一次把詳細資料帶出來
    profile: UserProfileSimple | None = Field(None, description="個人檔案")
    module_access: list[UserModuleAccessSimple] = Field(default=[], description="擁有的模組權限")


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

# =========================
# System Module (系統模組)
# =========================
class SystemModuleCreate(AutoSchema):
    code: str = Field(..., description="系統模組唯一代碼 (建議使用小寫英文及底線)",
                      examples=["diet_log", "fitness_tracker"])
    name: str = Field(..., description="模組顯示名稱 (提供給前端顯示用)", examples=["飲食紀錄", "健身追蹤"])
    description: str | None = Field(None, description="模組的詳細功能說明", examples=["追蹤每日熱量與巨量營養素"])


class SystemModuleUpdate(AutoSchema):
    name: str | None = Field(None, description="模組顯示名稱", examples=["新版飲食紀錄"])
    description: str | None = Field(None, description="模組的詳細功能說明")
    is_active: bool | None = Field(None, description="全域啟用狀態。若設為 False，所有使用者皆無法使用此模組")


class SystemModuleRead(AutoSchema):
    id: int = Field(..., description="模組 ID")
    code: str = Field(..., description="系統模組唯一代碼")
    name: str = Field(..., description="模組顯示名稱")
    description: str | None = Field(None, description="模組的詳細功能說明")
    is_active: bool = Field(..., description="全域啟用狀態")


# =========================
# User Module Access (使用者授權)
# =========================
class UserModuleAccessRead(AutoSchema):
    id: int = Field(..., description="授權紀錄 ID")
    user_id: int = Field(..., description="申請者 ID")
    module_id: int = Field(..., description="對應的模組 ID")
    status: str = Field(..., description="授權狀態 (pending: 待審核, active: 啟用, rejected: 停用)")
    admin_note: str | None = Field(None, description="管理員審核備註")
    created_at: datetime = Field(..., description="紀錄建立時間")
    updated_at: datetime = Field(..., description="最後狀態更新時間")

    # --- 扁平化展示欄位 (來自關聯表) ---
    module_code: str = Field(..., description="模組代碼 (方便前端直接判斷)")
    module_name: str = Field(..., description="模組名稱 (方便前端直接顯示)")
    username: str | None = Field(None, description="申請者帳號")
    email: str = Field(..., description="申請者信箱")
