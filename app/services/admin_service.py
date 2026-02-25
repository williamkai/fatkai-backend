from collections.abc import Sequence
from typing import Any

from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError
from app.models import SystemModule, User, UserModuleAccess, UserRole
from app.repositories import SystemModuleRepository, UserModuleAccessRepository, UserRepository, UserRoleRepository
from app.schemas.admin_schema import (
    SystemModuleCreate,
    SystemModuleUpdate,
    UserRoleCreate,
    UserRoleUpdate,
    UserUpdateAdmin,
    UserSearchParams,
    UserReadAdmin,
)
from app.schemas.response import PageResponseSchema


class AdminService:
    def __init__(
            self,
            system_module_repo: SystemModuleRepository,
            user_module_access_repo: UserModuleAccessRepository,
            user_repo: UserRepository,
            role_repo: UserRoleRepository,
    ):
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.user_repo = user_repo
        self.role_repo = role_repo

    # =========================
    # 使用者帳號管理 (User Management)
    # =========================
    async def get_users(
            self,
            params: UserSearchParams
    ) -> PageResponseSchema[UserReadAdmin]:
        """[Admin] 取得所有使用者列表"""
        # 直接呼叫 user_repo 的方法
        return await self.user_repo.get_paged_list(
            page=params.page,
            per_page=params.per_page,  # 👈 這裡同步改為 per_page
            keyword=params.keyword,
            is_active=params.is_active
        )

    async def update_user_status(self, user_id: int, obj_in: UserUpdateAdmin) -> User:
        """[Admin] 修改使用者狀態"""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        # 執行更新
        update_data = obj_in.model_dump(exclude_unset=True)
        return await self.user_repo.update(user_id, update_data)

    # =========================
    # System Module 管理
    # =========================
    async def get_all_modules(self) -> Sequence[SystemModule]:
        return await self.system_module_repo.get_all()

    async def init_module(self, obj_in: SystemModuleCreate) -> SystemModule:
        if await self.system_module_repo.get_by_code(obj_in.code):
            raise ConflictError(message=f"模組代碼 {obj_in.code} 已存在")

        data = obj_in.model_dump()
        data["is_active"] = True
        return await self.system_module_repo.create(data)

    async def update_module(self, module_id: int, obj_in: SystemModuleUpdate) -> SystemModule:
        module = await self.system_module_repo.get_by_id(module_id)
        if not module:
            raise NotFoundError(message="找不到該模組")

        update_data = obj_in.model_dump(exclude_unset=True)
        return await self.system_module_repo.update(module_id, update_data)

    async def delete_module(self, module_id: int) -> bool:
        if not await self.system_module_repo.get_by_id(module_id):
            raise NotFoundError(message="找不到該模組")
        return await self.system_module_repo.delete(module_id)

    # =========================
    # User Module Access 授權管理
    # =========================
    async def get_user_access_records(self, user_id: int) -> Sequence[UserModuleAccess]:
        """獲取特定使用者的所有授權紀錄"""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        # 利用 ORM 的 lazy="selectin" 特性，直接讀取使用者的 module_access
        return user.module_access

    async def grant_module_access(self, user_id: int, module_code: str) -> UserModuleAccess:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if existing:
            if existing.status != "active":
                return await self.user_module_access_repo.update(existing.id, {"status": "active"})
            return existing

        return await self.user_module_access_repo.create({
            "user_id": user_id,
            "module_id": module.id,
            "status": "active"
        })

    async def revoke_module_access(self, user_id: int, module_code: str) -> UserModuleAccess:
        """撤銷授權 (將狀態改為 rejected)"""
        module = await self.system_module_repo.get_by_code(module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if not existing:
            raise NotFoundError(message="該使用者原本就沒有此模組權限")

        return await self.user_module_access_repo.update(existing.id,
                                                         {"status": "rejected", "admin_note": "管理員手動撤銷"})

    async def search_access_records(
            self,
            keyword: str | None,
            module_code: str | None,
            status: str | None,
            page: int,
            per_page: int
    ) -> dict[str, Any]:
        """[Admin] 搜尋授權紀錄"""
        return await self.user_module_access_repo.search_access_records(
            keyword=keyword,
            module_code=module_code,
            status=status,
            page=page,
            per_page=per_page
        )

    # =========================
    # User Role 管理 🔥 新增
    # =========================
    async def get_all_roles(self) -> Sequence[UserRole]:
        return await self.role_repo.get_all()

    async def create_role(self, obj_in: UserRoleCreate) -> UserRole:
        if await self.role_repo.get_by_name(obj_in.name):
            raise ConflictError(message=f"角色代碼 {obj_in.name} 已存在")

        # 如果新角色設為 Default，需要把舊的 Default 取消嗎？
        # 通常系統只能有一個 Default，這裡簡化處理：
        # 若設為 default，則需檢查業務邏輯 (可選)

        return await self.role_repo.create(obj_in.model_dump())

    async def update_role(self, role_id: int, obj_in: UserRoleUpdate) -> UserRole:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        if role.name == "admin"and obj_in.permissions is not None and "all" not in obj_in.permissions:
            raise BusinessError(message="無法移除超級管理員的權限")

        return await self.role_repo.update(role_id, obj_in.model_dump(exclude_unset=True))

    async def delete_role(self, role_id: int) -> bool:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        # 🛡️ 保護機制
        if role.name == "admin":
            raise BusinessError(message="無法刪除系統預設管理員角色")
        if role.is_default:
            raise BusinessError(message="無法刪除系統預設會員角色 (請先指定其他角色為 Default)")

        # TODO: 檢查是否有 User 正在使用此 Role，若有則禁止刪除 (需要 UserRepo 配合 count)

        return await self.role_repo.delete(role_id)
