from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    ModuleAccessSearchParams,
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
from app.shared.base_schema import PageData
from app.shared.constants import ModuleAccessStatus, Permission, RoleName

_PERMISSION_REAUTH_PREFIX = "permission_reauth:"
_PERMISSION_REAUTH_TTL = 60 * 60  # 1 小時，足夠覆蓋所有 access token 有效期


class AdminService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        redis: Redis,
    ) -> None:
        self.session = session
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.redis = redis

    # =========================
    # 使用者帳號管理
    # =========================
    async def get_users(self, params: UserSearchParams) -> PageData[UserReadAdmin]:
        page_data = await self.user_repo.get_all_users(
            page=params.page,
            per_page=params.per_page,
            keyword=params.keyword,
            is_active=params.is_active,
            role_id=params.role_id,
        )
        return PageData[UserReadAdmin](
            items=[UserReadAdmin.model_validate(m) for m in page_data.items],
            total=page_data.total,
            page=page_data.page,
            per_page=page_data.per_page,
            total_pages=page_data.total_pages,
        )

    async def update_user_status(self, user_id: int, obj_in: UserUpdateAdmin) -> UserReadAdmin:
        update_data = obj_in.model_dump(exclude_unset=True)
        user = await self.user_repo.update(user_id, update_data)

        if not user:
            raise NotFoundError(message="使用者不存在")
        await self.session.commit()

        # 角色或啟用狀態變更時，強制使用者重新換證
        if "is_active" in update_data or "role_id" in update_data:
            await self._flag_reauth(user.user_uuid)

        return UserReadAdmin.model_validate(user)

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
        await self.session.commit()
        return SystemModuleRead.model_validate(system_module)

    async def update_module(self, module_id: int, obj_in: SystemModuleUpdate) -> SystemModuleRead:
        module = await self.system_module_repo.get_by_id(module_id)
        if not module:
            raise NotFoundError(message="找不到該模組")
        system_module = await self.system_module_repo.update(module_id, obj_in.model_dump(exclude_unset=True))
        await self.session.commit()
        return SystemModuleRead.model_validate(system_module)

    async def delete_module(self, module_id: int) -> bool:
        if not await self.system_module_repo.get_by_id(module_id):
            raise NotFoundError(message="找不到該模組")
        await self.system_module_repo.delete(module_id)
        await self.session.commit()
        return True

    # =========================
    # User Module Access 授權管理
    # =========================
    async def get_user_access_records(self, user_id: int) -> list[UserModuleAccessRead]:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        user_module_access = await self.user_module_access_repo.get_records_by_user_id(user_id)
        return [UserModuleAccessRead.model_validate(module) for module in user_module_access]

    async def grant_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        module = await self.system_module_repo.get_by_code(obj_in.module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)

        if existing:
            if existing.status == ModuleAccessStatus.ACTIVE:
                return UserModuleAccessRead.model_validate(existing)

            await self.user_module_access_repo.update_instance(
                db_obj=existing,
                obj_in={"status": ModuleAccessStatus.ACTIVE},
            )
        else:
            await self.user_module_access_repo.create(
                {"user_id": user_id, "module_id": module.id, "status": ModuleAccessStatus.ACTIVE}
            )
        await self.session.commit()

        # 模組授權變更，強制使用者重新換證取得新的 active_modules
        await self._flag_reauth(user.user_uuid)

        final_record = await self.user_module_access_repo.get_record(user_id, module.id)
        return UserModuleAccessRead.model_validate(final_record)

    async def revoke_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        module = await self.system_module_repo.get_by_code(obj_in.module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if not existing or existing.status == ModuleAccessStatus.REVOKED:
            raise NotFoundError(message="該使用者原本就沒有此模組權限")

        await self.user_module_access_repo.update(
            existing.id,
            {"status": ModuleAccessStatus.REVOKED, "admin_note": "管理員手動撤銷"},
        )
        await self.session.commit()

        # 模組撤銷，強制使用者重新換證（舊 token 仍帶有被撤銷的模組）
        await self._flag_reauth(user.user_uuid)

        final_record = await self.user_module_access_repo.get_record(user_id, module.id)
        return UserModuleAccessRead.model_validate(final_record)

    async def search_access_records(self, params: ModuleAccessSearchParams) -> PageData[UserModuleAccessRead]:
        page_data_models = await self.user_module_access_repo.search_access_records(
            keyword=params.keyword,
            module_code=params.module_code,
            status=params.status,
            page=params.page,
            per_page=params.per_page,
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
        return [UserRoleRead.model_validate(role) for role in all_user_role]

    async def create_role(self, obj_in: UserRoleCreate) -> UserRoleRead:
        if await self.role_repo.get_by_name(obj_in.name):
            raise ConflictError(message=f"角色代碼 {obj_in.name} 已存在")
        user_role = await self.role_repo.create(obj_in.model_dump())
        await self.session.commit()
        return UserRoleRead.model_validate(user_role)

    async def update_role(self, role_id: int, obj_in: UserRoleUpdate) -> UserRoleRead:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        # 使用 Enum 取代魔法字串 "admin" 和 "all"
        if role.name == RoleName.ADMIN and obj_in.permissions is not None and Permission.ALL not in obj_in.permissions:
            raise BusinessError(message="無法移除超級管理員的權限")
        user_role = await self.role_repo.update(role_id, obj_in.model_dump(exclude_unset=True))
        await self.session.commit()
        return UserRoleRead.model_validate(user_role)

    async def delete_role(self, role_id: int) -> bool:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        if role.name == RoleName.ADMIN:
            raise BusinessError(message="無法刪除系統預設管理員角色")
        if role.is_default:
            raise BusinessError(message="無法刪除系統預設會員角色 (請先指定其他角色為 Default)")

        await self.role_repo.delete(role_id)
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _flag_reauth(self, user_uuid: str) -> None:
        """標記該 user 的 access token 需重新換證（因為權限/角色/狀態已變更）。"""
        await self.redis.setex(f"{_PERMISSION_REAUTH_PREFIX}{user_uuid}", _PERMISSION_REAUTH_TTL, "1")
