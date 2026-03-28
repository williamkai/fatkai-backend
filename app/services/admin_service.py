from app.core.constants import ModuleAccessStatus, RoleName
from app.core.exceptions.types import BusinessError, ConflictError, NotFoundError
from app.models import User, UserModuleAccess
from app.repositories import SystemModuleRepository, UserModuleAccessRepository, UserRepository, UserRoleRepository
from app.schemas.admin_schema import (
    SystemModuleCreate,
    SystemModuleRead,
    SystemModuleUpdate,
    UserModuleAccessRead,
    UserReadAdmin,
    UserRoleCreate,
    UserRoleRead,
    UserRoleUpdate,
    UserSearchParams,
    UserUpdateAdmin,
)
from app.schemas.base import PageData, PageResponseSchema


class AdminService:
    def __init__(
        self,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
    ) -> None:
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.user_repo = user_repo
        self.role_repo = role_repo

    # =========================
    # 使用者帳號管理
    # =========================
    async def get_users(self, params: UserSearchParams) -> PageResponseSchema[UserReadAdmin]:
        return await self.user_repo.get_all_users(
            page=params.page,
            per_page=params.per_page,
            keyword=params.keyword,
            is_active=params.is_active,
            role_id=params.role_id,
        )

    async def update_user_status(self, user_id: int, obj_in: UserUpdateAdmin) -> User:
        update_data = obj_in.model_dump(exclude_unset=True)
        user = await self.user_repo.update(user_id, update_data)

        if not user:
            raise NotFoundError(message="使用者不存在")

        return user

    # =========================
    # System Module 管理
    # =========================
    async def get_all_modules(self) -> list[SystemModuleRead]:
        all_modules = await self.system_module_repo.get_all()
        return [SystemModuleRead.model_validate(module) for module in all_modules]

    async def init_module(self, obj_in: SystemModuleCreate) -> SystemModuleRead:
        if await self.system_module_repo.get_by_code(obj_in.code):
            raise ConflictError(message=f"模組代碼 {obj_in.code} 已存在")

        data = obj_in.model_dump()
        data["is_active"] = True
        system_module = await self.system_module_repo.create(data)
        return SystemModuleRead.model_validate(system_module)

    async def update_module(self, module_id: int, obj_in: SystemModuleUpdate) -> SystemModuleRead:
        module = await self.system_module_repo.get_by_id(module_id)
        if not module:
            raise NotFoundError(message="找不到該模組")
        system_module = await self.system_module_repo.update(module_id, obj_in.model_dump(exclude_unset=True))
        return SystemModuleRead.model_validate(system_module)

    async def delete_module(self, module_id: int) -> bool:
        if not await self.system_module_repo.get_by_id(module_id):
            raise NotFoundError(message="找不到該模組")
        return await self.system_module_repo.delete(module_id)

    # =========================
    # User Module Access 授權管理
    # =========================
    async def get_user_access_records(self, user_id: int) -> list[UserModuleAccessRead]:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        user_moeule_access = await self.user_module_access_repo.get_records_by_user_id(user_id)
        return [UserModuleAccessRead.model_validate(module) for module in user_moeule_access]

    async def grant_module_access(self, user_id: int, module_code: str) -> UserModuleAccessRead:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if existing:
            if existing.status != ModuleAccessStatus.ACTIVE:
                update_result = await self.user_module_access_repo.update(
                    existing.id,
                    {"status": ModuleAccessStatus.ACTIVE},
                )
                updated = await self.user_module_access_repo.get_record(user_id, module.id)
                return updated or update_result or existing
            return existing

        create_result = await self.user_module_access_repo.create(
            {"user_id": user_id, "module_id": module.id, "status": ModuleAccessStatus.ACTIVE}
        )
        created = await self.user_module_access_repo.get_record(user_id, module.id)
        return created or create_result

    async def revoke_module_access(self, user_id: int, module_code: str) -> UserModuleAccess:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if not existing:
            raise NotFoundError(message="該使用者原本就沒有此模組權限")

        update_result = await self.user_module_access_repo.update(
            existing.id,
            {"status": ModuleAccessStatus.REVOKED, "admin_note": "管理員手動撤銷"},
        )
        updated = await self.user_module_access_repo.get_record(user_id, module.id)
        return updated or update_result or existing

    async def search_access_records(
        self, keyword: str | None, module_code: str | None, status: str | None, page: int, per_page: int
    ) -> PageData[UserModuleAccessRead]:
        page_data_models = await self.user_module_access_repo.search_access_records(
            keyword=keyword, module_code=module_code, status=status, page=page, per_page=per_page
        )
        view_models = [UserModuleAccessRead.model_validate(m) for m in page_data_models.items]
        return PageData[UserModuleAccessRead](
            items=view_models,
            total=page_data_models.total,
            page=page_data_models.page,
            per_page=page_data_models.per_page,
            total_pages=page_data_models.total_pages,
        )

    # =========================
    # User Role 管理
    # =========================
    async def get_all_roles(self) -> list[UserRoleRead]:
        all_user_role = await self.role_repo.get_all()
        return [UserRoleRead.model_validate(UserRole) for UserRole in all_user_role]

    async def create_role(self, obj_in: UserRoleCreate) -> UserRoleRead:
        if await self.role_repo.get_by_name(obj_in.name):
            raise ConflictError(message=f"角色代碼 {obj_in.name} 已存在")
        user_role = await self.role_repo.create(obj_in.model_dump())
        return UserRoleRead.model_validate(user_role)

    async def update_role(self, role_id: int, obj_in: UserRoleUpdate) -> UserRoleRead:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        # 使用 Enum 取代魔法字串 "admin" 和 "all"
        if role.name == RoleName.ADMIN and obj_in.permissions is not None and "all" not in obj_in.permissions:
            raise BusinessError(message="無法移除超級管理員的權限")
        user_role = await self.role_repo.update(role_id, obj_in.model_dump(exclude_unset=True))
        return UserRoleRead.model_validate(user_role)

    async def delete_role(self, role_id: int) -> bool:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        if role.name == RoleName.ADMIN:
            raise BusinessError(message="無法刪除系統預設管理員角色")
        if role.is_default:
            raise BusinessError(message="無法刪除系統預設會員角色 (請先指定其他角色為 Default)")

        return await self.role_repo.delete(role_id)
