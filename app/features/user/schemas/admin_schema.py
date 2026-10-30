from datetime import datetime
from typing import Annotated, Self

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import MODULE_ACCESS_BULK_GRANT_MAX_USERS, ModuleAccessStatus, ModuleCode, RoleName
from app.shared.types import PublicUserUuid

# 角色權限清單：v1 runtime 不用於授權，仍限制筆數與單項長度以免寫入無界資料
RolePermissions = Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(max_length=50)]

_MODULE_ACCESS_STATUS_DESCRIPTION = "pending：待審核；active：已授權；rejected：申請遭拒；revoked：已授權後撤銷"


class UserSearchParams(AutoSchema):
    """
    [查詢參數封裝] 管理端使用者列表查詢

    注意：原本有 UserSearchParams 和 AdminUserSearchParams 兩個幾乎重複的 schema，
    已合併為一個，role_id 篩選為可選欄位。
    """

    page: int = Field(default=1, ge=1, description="當前頁碼")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    keyword: str | None = Field(default=None, max_length=100, description="搜尋帳號、信箱或暱稱")
    is_active: bool | None = Field(default=None, description="過濾啟用狀態 (True: 正常, False: 停權)")
    role_id: int | None = Field(default=None, description="篩選角色 ID")


class UserUpdateAdmin(AutoSchema):
    """[更新請求] 管理員修改使用者狀態 (Patch)"""

    is_active: bool | None = Field(
        default=None, description="帳號啟用狀態", examples=[True], json_schema_extra=omit_null_in_json_schema
    )
    role_id: int | None = Field(
        default=None, description="變更角色 ID", examples=[2], json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_null_fields(self) -> UserUpdateAdmin:
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("is_active 不可設為 null")
        if "role_id" in self.model_fields_set and self.role_id is None:
            raise ValueError("role_id 不可設為 null")
        return self


class UserProfileSimple(AutoSchema):
    """[Helper] 內嵌在使用者列表中的簡略個資"""

    # 資料最小化：只帶管理列表需要的欄位，不含性別與申請用途
    nickname: str | None = Field(default=None, description="暱稱")
    avatar_url: str | None = Field(default=None, description="頭像連結")


class UserModuleAccessSimple(AutoSchema):
    """[Helper] 內嵌在使用者列表中的權限狀態"""

    module_code: str = Field(..., description="模組代碼")
    module_name: str = Field(..., description="模組名稱")
    status: ModuleAccessStatus = Field(..., description=_MODULE_ACCESS_STATUS_DESCRIPTION)


class UserReadAdmin(AutoSchema):
    """[回傳格式] 完整的使用者資訊 (包含 Profile 與 權限)"""

    id: int = Field(..., description="User ID")
    user_uuid: PublicUserUuid
    username: str | None = Field(default=None, description="帳號")
    email: str = Field(..., description="信箱")
    is_active: bool = Field(..., description="啟用狀態")
    created_at: datetime = Field(..., description="註冊時間")
    role_id: int = Field(..., description="角色 ID")
    role_name: str = Field(..., description="角色名稱")

    profile: UserProfileSimple | None = Field(default=None, description="個人檔案")
    module_access: list[UserModuleAccessSimple] = Field(default_factory=list, description="擁有的模組權限")


class SystemModuleUpdate(AutoSchema):
    """[更新請求] 修改系統模組"""

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="模組顯示名稱",
        json_schema_extra=omit_null_in_json_schema,
    )
    description: str | None = Field(default=None, max_length=1000, description="功能說明")
    is_active: bool | None = Field(
        default=None, description="全域啟用狀態 (False 代表該功能維護中)", json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_null_fields(self) -> Self:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name 不可設為 null")

        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("is_active 不可設為 null")

        return self


class SystemModuleRead(AutoSchema):
    """[回傳格式] 系統模組詳情"""

    id: int = Field(..., description="模組 ID")
    code: str = Field(..., description="系統模組唯一代碼")
    name: str = Field(..., description="模組顯示名稱")
    description: str | None = Field(default=None, description="功能說明")
    is_active: bool = Field(..., description="全域啟用狀態")


class ModuleAccessBulkGrantInput(AutoSchema):
    """管理員批量開通模組給多個指定使用者"""

    module_code: ModuleCode = Field(..., description="要開通的模組代碼", examples=["FOOD_LIB"])
    user_ids: list[int] = Field(
        ...,
        min_length=1,
        max_length=MODULE_ACCESS_BULK_GRANT_MAX_USERS,
        description=f"要開通的使用者 id 清單（1 至 {MODULE_ACCESS_BULK_GRANT_MAX_USERS} 筆）",
        examples=[[1, 2, 3]],
    )


class ModuleAccessBulkGrantResult(AutoSchema):
    """[回傳格式] 批量開通結果摘要"""

    granted_count: int = Field(..., description="本次新開通（原本沒有或非 active）的使用者數")
    already_active_count: int = Field(..., description="原本就已是 active、未變動的使用者數")
    failed_count: int = Field(..., description="處理失敗的使用者數：請求的 id 不存在，或處理過程中失敗（例如被刪除）")
    total_user_count: int = Field(..., description="請求的使用者總數（user_ids 去重後的數量）")


class ModuleAccessInput(AutoSchema):
    """管理員開通模組、拒絕申請或撤銷授權"""

    module_code: ModuleCode = Field(..., description="要開通、拒絕申請或撤銷授權的模組代碼", examples=["FOOD_LIB"])


class ModuleAccessSearchParams(AutoSchema):
    """[搜尋參數封裝] Admin 模組授權紀錄搜尋參數"""

    keyword: str | None = Field(default=None, max_length=100, description="搜尋使用者 Email 或 Username")
    module_code: ModuleCode | None = Field(default=None, description="過濾模組代碼 (如: DIET_LOG)")
    status: ModuleAccessStatus | None = Field(
        default=None, description=f"過濾狀態（{_MODULE_ACCESS_STATUS_DESCRIPTION}）"
    )
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")


class UserModuleAccessRead(AutoSchema):
    """[回傳格式] 授權紀錄詳情"""

    id: int = Field(..., description="授權紀錄 ID")
    user_id: int = Field(..., description="申請者 ID")
    module_id: int = Field(..., description="對應的模組 ID")
    status: ModuleAccessStatus = Field(..., description=_MODULE_ACCESS_STATUS_DESCRIPTION)
    admin_note: str | None = Field(default=None, description="管理員審核備註")
    created_at: datetime = Field(..., description="申請時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    module_code: str = Field(..., description="模組代碼")
    module_name: str = Field(..., description="模組名稱")
    username: str | None = Field(default=None, description="申請者帳號")
    email: str = Field(..., description="申請者信箱")


class UserRoleCreate(AutoSchema):
    """[建立] 新增角色（v1 僅允許 admin／user）"""

    name: RoleName = Field(..., description="角色代碼（v1 僅 admin 或 user）", examples=[RoleName.USER])
    display_name: str = Field(..., min_length=1, max_length=50, description="顯示名稱", examples=["一般會員"])
    permissions: RolePermissions = Field(default_factory=list, description="權限列表（v1 runtime 未用於授權）")
    is_default: bool = Field(default=False, description="是否為新註冊用戶的預設角色")


class UserRoleUpdate(AutoSchema):
    """[更新] 修改角色"""

    display_name: str | None = Field(
        default=None, min_length=1, max_length=50, json_schema_extra=omit_null_in_json_schema
    )
    permissions: RolePermissions | None = Field(
        default=None, description="權限列表 (全量覆蓋)", json_schema_extra=omit_null_in_json_schema
    )
    is_default: bool | None = Field(None, json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="after")
    def reject_explicit_null_fields(self) -> Self:
        if "display_name" in self.model_fields_set and self.display_name is None:
            raise ValueError("display_name 不可設為 null")

        if "permissions" in self.model_fields_set and self.permissions is None:
            raise ValueError("permissions 不可設為 null")

        if "is_default" in self.model_fields_set and self.is_default is None:
            raise ValueError("is_default 不可設為 null")

        return self


class UserRoleRead(AutoSchema):
    """[回傳] 角色詳情"""

    id: int
    name: str
    display_name: str
    permissions: list[str]
    is_default: bool
