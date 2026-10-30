from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.user.models import SystemModule, User, UserModuleAccess, UserRole
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    ModuleAccessSearchParams,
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


class AdminService:
    def __init__(
        self,
        session: AsyncSession,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
    ) -> None:
        self.session = session
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo
        self.user_repo = user_repo
        self.role_repo = role_repo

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
        return PageData.from_pagination(
            page_data,
            [UserReadAdmin.model_validate(m) for m in page_data.items],
        )

    # =========================
    # System Module 管理
    # =========================
    async def get_all_modules(self) -> list[SystemModuleRead]:
        all_modules = await self.system_module_repo.get_all()
        return [SystemModuleRead.model_validate(module) for module in all_modules]

    # =========================
    # User Module Access 授權管理
    # =========================
    async def get_target_user_ids_for_bulk_grant(self, user_ids: list[int]) -> list[int]:
        """過濾出 `user_ids` 中實際存在的 id（不存在的靜默略過）。"""
        return await self.user_repo.get_existing_user_ids(user_ids)

    async def get_user_access_records(self, user_id: int) -> list[UserModuleAccessRead]:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        user_module_access = await self.user_module_access_repo.get_records_by_user_id(user_id)
        return [UserModuleAccessRead.model_validate(module) for module in user_module_access]

    async def search_access_records(self, params: ModuleAccessSearchParams) -> PageData[UserModuleAccessRead]:
        page_data_models = await self.user_module_access_repo.search_access_records(
            keyword=params.keyword,
            module_code=params.module_code,
            status=params.status,
            page=params.page,
            per_page=params.per_page,
        )
        view_models = [UserModuleAccessRead.model_validate(m) for m in page_data_models.items]
        return PageData.from_pagination(page_data_models, view_models)

    # =========================
    # User Role 管理
    # =========================
    async def get_all_roles(self) -> list[UserRoleRead]:
        all_user_role = await self.role_repo.get_all()
        return [UserRoleRead.model_validate(role) for role in all_user_role]

    async def create_role(self, obj_in: UserRoleCreate) -> UserRoleRead:
        """v1 僅允許 bootstrap 內建的 admin／user；schema 已限制 RoleName enum。"""
        if await self.role_repo.get_by_name(obj_in.name):
            raise ConflictError(message=f"角色代碼 {obj_in.name} 已存在")
        if obj_in.is_default:
            self._reject_non_user_as_default(obj_in.name)
            await self.role_repo.clear_default_flags()
        try:
            user_role = await self.role_repo.create(obj_in.model_dump())
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="預設角色設定衝突，請重試") from db_err
            raise
        return UserRoleRead.model_validate(user_role)

    async def update_role(self, role_id: int, obj_in: UserRoleUpdate) -> UserRoleRead:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        if role.name == RoleName.ADMIN and obj_in.permissions is not None and Permission.ALL not in obj_in.permissions:
            raise BusinessError(message="無法移除超級管理員的權限")

        update_data = obj_in.model_dump(exclude_unset=True)
        if "is_default" in update_data:
            if update_data["is_default"] is False:
                raise BusinessError(message="註冊預設角色不可清空，請改為將另一個 user 角色設為 default")
            self._reject_non_user_as_default(role.name)
            await self.role_repo.clear_default_flags()

        try:
            user_role = await self.role_repo.update(role_id, update_data)
            if user_role is None:
                # preflight 後角色被併發刪除：commit 前中止，避免回 500
                raise NotFoundError(message="角色不存在")
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="預設角色設定衝突，請重試") from db_err
            raise
        return UserRoleRead.model_validate(user_role)

    async def delete_role(self, role_id: int) -> bool:
        role = await self.role_repo.get_by_id(role_id)
        if not role:
            raise NotFoundError(message="角色不存在")

        if role.name in (RoleName.ADMIN, RoleName.USER):
            raise BusinessError(message="無法刪除系統內建角色")

        try:
            await self.role_repo.delete(role_id)
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="此角色仍有使用者綁定，請先移轉使用者後再刪除") from db_err
            raise
        return True

    async def _update_module_uncommitted(self, module_id: int, obj_in: SystemModuleUpdate) -> SystemModule:
        """更新模組並 flush；commit 與 Redis 停用集合同步由 UpdateSystemModuleUseCase 負責。"""
        module = await self.system_module_repo.get_by_id(module_id)
        if not module:
            raise NotFoundError(message="找不到該模組")
        system_module = await self.system_module_repo.update(module_id, obj_in.model_dump(exclude_unset=True))
        if system_module is None:
            raise NotFoundError(message="找不到該模組")
        return system_module

    async def _update_user_status_uncommitted(self, user_id: int, obj_in: UserUpdateAdmin) -> tuple[User, int | None]:
        update_data = obj_in.model_dump(exclude_unset=True)
        target = await self._get_full_user(user_id)
        new_role = await self._get_valid_role(update_data.get("role_id"))

        if new_role is not None and new_role.name == RoleName.ADMIN and not target.is_admin:
            raise BusinessError(message="admin 為唯一最高權限者，不可指派給其他使用者")

        would_deactivate = "is_active" in update_data and update_data["is_active"] is False
        would_demote = bool(new_role is not None and target.is_admin and new_role.name != RoleName.ADMIN.value)
        if target.is_admin and (would_deactivate or would_demote):
            raise BusinessError(message="不可停權或降權唯一的管理員")

        # 只有值真的改變才 bump epoch：欄位出現在 PATCH body 但值與現況相同（no-op）時，
        # 不該強迫該使用者現有有效的 access token 被判定為 stale。
        # role 比對用 target.role_name（RoleName StrEnum）對 new_role.name（str），與上面
        # would_demote 判斷同一個 role identity 概念，不用 role_id：new_role 是查詢後的
        # UserRole 物件，None 代表這次 PATCH 沒有要變更角色。
        # 必須在 update() 前判斷：update() 以 populate_existing 重載同一 identity 的 User，
        # target 會被覆寫成新值，事後比對永遠相等而漏掉 epoch bump。
        is_active_changed = "is_active" in update_data and update_data["is_active"] != target.is_active
        role_changed = new_role is not None and new_role.name != target.role_name

        user = await self.user_repo.update(user_id, update_data)
        if not user:
            raise NotFoundError(message="使用者不存在")

        new_epoch = None
        if is_active_changed or role_changed:
            new_epoch = await self.user_repo.increment_permission_epoch(user_id)
        return user, new_epoch

    async def _grant_module_access_uncommitted(
        self, user_id: int, obj_in: ModuleAccessInput
    ) -> tuple[UserModuleAccess, int | None]:
        module = await self.system_module_repo.get_by_code(obj_in.module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        await self._get_existing_user(user_id)
        existing = await self.user_module_access_repo.get_record(user_id, module.id)
        if existing and existing.status == ModuleAccessStatus.ACTIVE:
            # no-op：模組已是目標狀態，不 bump epoch，呼叫端據此略過 prepublish/repair。
            return existing, None
        if existing:
            changed = await self.user_module_access_repo.set_status_if_changed(
                user_id, module.id, ModuleAccessStatus.ACTIVE, clear_admin_note=True
            )
        else:
            changed = await self._insert_active_access(user_id, module.id)

        final_record = await self.user_module_access_repo.get_record(user_id, module.id)
        if final_record is None:
            raise DatabaseError(message="模組授權寫入失敗")
        # 並行 grant 已由另一請求轉為 ACTIVE：本請求是 no-op，不重複 bump epoch
        new_epoch = await self.user_repo.increment_permission_epoch(user_id) if changed else None
        return final_record, new_epoch

    async def _revoke_module_access_uncommitted(
        self, user_id: int, obj_in: ModuleAccessInput
    ) -> tuple[UserModuleAccess, int | None]:
        module = await self.system_module_repo.get_by_code(obj_in.module_code)
        if not module:
            raise NotFoundError(message="模組不存在")

        await self._get_existing_user(user_id)
        existing = await self.user_module_access_repo.get_record(user_id, module.id, for_update=True)
        if not existing:
            raise NotFoundError(message="該使用者原本就沒有此模組權限")
        if existing.status in {ModuleAccessStatus.REJECTED, ModuleAccessStatus.REVOKED}:
            # no-op：模組已是目標狀態，不 bump epoch，呼叫端據此略過 prepublish/repair。
            return existing, None

        was_active = existing.status == ModuleAccessStatus.ACTIVE
        target_status = ModuleAccessStatus.REVOKED if was_active else ModuleAccessStatus.REJECTED
        admin_note = "管理員手動撤銷" if was_active else "管理員拒絕申請"
        changed = await self.user_module_access_repo.set_status_if_changed(
            user_id, module.id, target_status, admin_note=admin_note
        )
        # 拒絕 PENDING 不改變 active_modules；僅撤銷 ACTIVE 時使既有 token 失效。
        new_epoch = await self.user_repo.increment_permission_epoch(user_id) if changed and was_active else None
        final_record = await self.user_module_access_repo.get_record(user_id, module.id)
        if final_record is None:
            raise DatabaseError(message="模組授權寫入失敗")
        return final_record, new_epoch

    async def _insert_active_access(self, user_id: int, module_id: int) -> bool:
        """
        首次無 row 時建立 ACTIVE 授權，回傳是否由本請求造成轉態。
        並行 INSERT 競態（User apply 或另一個 Admin grant）時 SAVEPOINT 只回滾單筆，
        再對 winner row 條件式升為 ACTIVE：winner 已是 ACTIVE 則為 no-op（回 False）。
        """
        try:
            async with self.session.begin_nested():
                await self.user_module_access_repo.create(
                    {"user_id": user_id, "module_id": module_id, "status": ModuleAccessStatus.ACTIVE}
                )
        except DatabaseError as db_err:
            if not isinstance(db_err.__cause__, IntegrityError):
                raise
            return await self.user_module_access_repo.set_status_if_changed(
                user_id, module_id, ModuleAccessStatus.ACTIVE, clear_admin_note=True
            )
        return True

    async def _get_valid_role(self, role_id: int | None) -> UserRole | None:
        if role_id is None:
            return None
        new_role = await self.role_repo.get_by_id(role_id)
        if not new_role:
            raise NotFoundError(message="角色不存在")
        if new_role.name not in (RoleName.ADMIN, RoleName.USER):
            raise BusinessError(message="v1 僅支援 admin／user 角色")
        return new_role

    async def _get_full_user(self, user_id: int) -> User:
        return await self.user_repo.get_full_by_id(user_id)

    async def _get_existing_user(self, user_id: int) -> User:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        return user

    @staticmethod
    def _reject_non_user_as_default(role_name: str | RoleName) -> None:
        if role_name != RoleName.USER:
            raise BusinessError(message="僅 user 角色可設為公開註冊預設角色")
