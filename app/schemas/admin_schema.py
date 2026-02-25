# app/schemas/admin_schema.py
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Section 1] User Management (使用者管理)
# ==========================================

class UserSearchParams(AutoSchema):
    """
    [查詢參數封裝] 管理端使用者列表查詢
    """
    page: int = Field(default=1, ge=1, description="當前頁碼")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    # 預留未來擴充，例如關鍵字搜尋或狀態過濾
    keyword: str | None = Field(default=None, description="搜尋帳號或信箱")
    is_active: bool | None = Field(default=None, description="過濾啟用狀態")

# --- [Request] Search Params ---
class AdminUserSearchParams(AutoSchema):
    """
    [搜尋參數] 後台使用者列表篩選
    """
    keyword: str | None = Field(
        default=None,
        description="搜尋帳號、信箱或暱稱"
    )
    is_active: bool | None = Field(
        default=None,
        description="篩選啟用狀態 (True: 正常, False: 停權)"
    )
    role_id: int | None = Field(
        default=None,
        description="篩選角色 ID"
    )
    page: int = Field(default=1, ge=1, description="當前頁碼")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數")


# --- [Request] Update ---
class UserUpdateAdmin(AutoSchema):
    """
    [更新請求] 管理員修改使用者狀態 (Patch)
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
    # Admin 通常不直接改使用者個資 (nickname, etc.)，除非有特殊需求


# --- [Response] Read (Nested Helpers) ---
class UserProfileSimple(AutoSchema):
    """[Helper] 內嵌在使用者列表中的簡略個資"""
    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="申請用途")
    gender: str | None = Field(None, description="性別")
    avatar_url: str | None = Field(None, description="頭像連結")


class UserModuleAccessSimple(AutoSchema):
    """[Helper] 內嵌在使用者列表中的權限狀態"""
    module_code: str = Field(..., description="模組代碼")
    module_name: str = Field(..., description="模組名稱")
    status: str = Field(..., description="狀態 (active/pending/rejected)")


# --- [Response] Read (Main) ---
class UserReadAdmin(AutoSchema):
    """
    [回傳格式] 完整的使用者資訊 (包含 Profile 與 權限)
    """
    id: int = Field(..., description="User ID")
    user_uuid: str = Field(..., description="UUID")
    username: str | None = Field(None, description="帳號")
    email: str = Field(..., description="信箱")
    is_active: bool = Field(..., description="啟用狀態")
    created_at: datetime = Field(..., description="註冊時間")

    # 角色資訊
    role_id: int = Field(..., description="角色 ID")
    role_name: str = Field(..., description="角色名稱")

    # 🔥 巢狀資料：一次把詳細資料帶出來
    profile: UserProfileSimple | None = Field(None, description="個人檔案")
    module_access: list[UserModuleAccessSimple] = Field(default=[], description="擁有的模組權限")


# ==========================================
#  [Section 2] System Modules (系統模組管理)
# ==========================================

# --- [Request] Create ---
class SystemModuleCreate(AutoSchema):
    """[建立請求] 新增系統模組"""
    code: str = Field(
        ...,
        description="系統模組唯一代碼 (建議使用小寫英文及底線)",
        examples=["diet_log", "fitness_tracker"]
    )
    name: str = Field(..., description="模組顯示名稱", examples=["飲食紀錄"])
    description: str | None = Field(None, description="功能說明")


# --- [Request] Update ---
class SystemModuleUpdate(AutoSchema):
    """[更新請求] 修改系統模組"""
    name: str | None = Field(None, description="模組顯示名稱")
    description: str | None = Field(None, description="功能說明")
    is_active: bool | None = Field(None, description="全域啟用狀態 (False 代表該功能維護中)")


# --- [Response] Read ---
class SystemModuleRead(AutoSchema):
    """[回傳格式] 系統模組詳情"""
    id: int = Field(..., description="模組 ID")
    code: str = Field(..., description="系統模組唯一代碼")
    name: str = Field(..., description="模組顯示名稱")
    description: str | None = Field(None, description="功能說明")
    is_active: bool = Field(..., description="全域啟用狀態")


# ==========================================
#  [Section 3] User Module Access (授權管理)
# ==========================================

# --- [Request] Review (審核) ---
class ModuleAccessReview(AutoSchema):
    """
    [審核請求] 管理員批核使用者的模組申請
    """
    status: Literal["active", "rejected", "pending"] = Field(
        ...,
        description="審核結果 (active: 通過, rejected: 拒絕)"
    )
    admin_note: str | None = Field(None, description="管理員備註 (例如拒絕原因)")


# --- [Response] Read ---
class UserModuleAccessRead(AutoSchema):
    """[回傳格式] 授權紀錄詳情"""
    id: int = Field(..., description="授權紀錄 ID")
    user_id: int = Field(..., description="申請者 ID")
    module_id: int = Field(..., description="對應的模組 ID")
    status: str = Field(..., description="授權狀態")
    admin_note: str | None = Field(None, description="管理員審核備註")
    created_at: datetime = Field(..., description="申請時間")
    updated_at: datetime = Field(..., description="最後更新時間")

    # 扁平化欄位 (方便列表顯示)
    module_code: str = Field(..., description="模組代碼")
    module_name: str = Field(..., description="模組名稱")
    username: str | None = Field(None, description="申請者帳號")
    email: str = Field(..., description="申請者信箱")


# ==========================================
#  [Section 4] User Role (角色權限管理) 🔥 新增
# ==========================================

class UserRoleCreate(AutoSchema):
    """[建立] 新增角色"""
    name: str = Field(..., min_length=3, max_length=50, description="角色代碼 (如: editor)", examples=["editor"])
    display_name: str = Field(..., max_length=50, description="顯示名稱 (如: 編輯者)", examples=["編輯者"])
    permissions: list[str] = Field(default=[], description="權限列表", examples=[["manage_posts", "read_reports"]])
    is_default: bool = Field(False, description="是否為新註冊用戶的預設角色")

class UserRoleUpdate(AutoSchema):
    """[更新] 修改角色"""
    display_name: str | None = Field(None, max_length=50)
    permissions: list[str] | None = Field(None, description="權限列表 (全量覆蓋)")
    is_default: bool | None = Field(None)

class UserRoleRead(AutoSchema):
    """[回傳] 角色詳情"""
    id: int
    name: str
    display_name: str
    permissions: list[str]
    is_default: bool
    # 可以加一個 user_count 讓前端知道這個角色有多少人用，但需要 Repo 配合計算，暫時先不加
