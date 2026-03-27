from app.core.constants import ModuleAccessStatus
from app.core.exceptions.types import NotFoundError
from app.models import User
from app.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
from app.schemas.user_schema import AvailableModuleRead, ModuleApplyResult, UserProfileUpdate, UserRead


class UserService:
    def __init__(
        self,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        user_profile_repo: UserProfileRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
    ) -> None:
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.user_profile_repo = user_profile_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo

    async def get_me(self, user_uuid: str) -> UserRead:
        user = await self.user_repo.get_by_uuid(user_uuid)
        if not user:
            raise NotFoundError(message="使用者不存在")
        return UserRead.model_validate(user)

    async def update_me(self, user_uuid: str, obj_in: UserProfileUpdate) -> UserRead:
        update_data = obj_in.model_dump(exclude_unset=True)
        user = await self.user_repo.update_profile(user_uuid=user_uuid, profile_data=update_data)
        return UserRead.model_validate(user)

    async def get_available_modules(self, user: User) -> list[AvailableModuleRead]:
        all_modules = await self.system_module_repo.get_all()
        my_access_map = {access.module_id: access.status for access in user.module_access}

        result = []
        for mod in all_modules:
            if not mod.is_active:
                continue

            status = my_access_map.get(mod.id, "none")

            result.append(
                AvailableModuleRead(code=mod.code, name=mod.name, description=mod.description, current_status=status)
            )

        return result

    async def apply_module(self, user: User, module_code: str) -> ModuleApplyResult:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module or not module.is_active:
            raise NotFoundError(message="該模組不存在或未開放申請")

        existing = await self.user_module_access_repo.get_record(user.id, module.id)
        if existing:
            if existing.status == ModuleAccessStatus.ACTIVE:
                return ModuleApplyResult(status=ModuleAccessStatus.ACTIVE, detail="您已擁有此權限，無需重複申請")
            if existing.status == ModuleAccessStatus.PENDING:
                return ModuleApplyResult(status=ModuleAccessStatus.PENDING, detail="申請審核中，請耐心等候")
            if existing.status == ModuleAccessStatus.REJECTED:
                await self.user_module_access_repo.update(
                    existing.id,
                    {"status": ModuleAccessStatus.PENDING, "admin_note": None},
                )
                return ModuleApplyResult(status=ModuleAccessStatus.PENDING, detail="已重新送出申請")

        await self.user_module_access_repo.create(
            {
                "user_id": user.id,
                "module_id": module.id,
                "status": ModuleAccessStatus.PENDING,
            }
        )

        return ModuleApplyResult(status=ModuleAccessStatus.PENDING, detail="申請已送出")
