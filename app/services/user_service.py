from app.core.constants import ModuleAccessStatus, RoleName
from app.core.exceptions.types import ConflictError, NotFoundError
from app.core.security import hash_password
from app.models import User
from app.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
)
from app.schemas.user_schema import AvailableModuleRead, UserCreate, UserProfileUpdate


class UserService:
    DEFAULT_ROLE_NAME = RoleName.USER.value  # 使用 Enum，不再硬編碼字串

    def __init__(
        self,
        user_repo: UserRepository,
        role_repo: UserRoleRepository,
        user_profile_repo: UserProfileRepository,
        system_module_repo: SystemModuleRepository,
        user_module_access_repo: UserModuleAccessRepository,
    ):
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.user_profile_repo = user_profile_repo
        self.system_module_repo = system_module_repo
        self.user_module_access_repo = user_module_access_repo

    async def register_user(self, obj_in: UserCreate) -> User:
        if await self.user_repo.get_by_email(obj_in.email):
            raise ConflictError(message="此 Email 已經被註冊")

        if await self.user_repo.get_by_username(obj_in.username):
            raise ConflictError(message="此使用者名稱已經被使用")

        role = await self.role_repo.get_by_name(self.DEFAULT_ROLE_NAME)
        if not role:
            raise NotFoundError(message=f"系統錯誤：找不到預設角色 '{self.DEFAULT_ROLE_NAME}'")

        user_data = obj_in.model_dump(exclude={"password"})
        user_data["password_hash"] = hash_password(obj_in.password)
        user_data["role_id"] = role.id

        return await self.user_repo.create(user_data)

    async def get_me(self, user_id: int) -> User:
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")
        return user

    async def update_me(self, user: User, obj_in: UserProfileUpdate) -> User:
        update_data = obj_in.model_dump(exclude_unset=True)
        await self.user_profile_repo.upsert(user.id, update_data)
        await self.user_repo.db.refresh(user)
        return user

    async def get_available_modules(self, user: User) -> list[AvailableModuleRead]:
        all_modules = await self.system_module_repo.get_all()
        my_access_map = {access.module_id: access.status for access in user.module_access}

        result = []
        for mod in all_modules:
            if not mod.is_active:
                continue

            status = my_access_map.get(mod.id, ModuleAccessStatus.NONE.value)

            result.append(
                AvailableModuleRead(code=mod.code, name=mod.name, description=mod.description, current_status=status)
            )

        return result

    async def apply_module(self, user: User, module_code: str) -> str:
        module = await self.system_module_repo.get_by_code(module_code)
        if not module or not module.is_active:
            raise NotFoundError(message="該模組不存在或未開放申請")

        existing = await self.user_module_access_repo.get_record(user.id, module.id)
        if existing:
            if existing.status == ModuleAccessStatus.ACTIVE.value:
                return "您已擁有此權限，無需重複申請"
            if existing.status == ModuleAccessStatus.PENDING.value:
                return "申請審核中，請耐心等候"
            if existing.status == ModuleAccessStatus.REJECTED.value:
                await self.user_module_access_repo.update(
                    existing.id,
                    {"status": ModuleAccessStatus.PENDING.value, "admin_note": None},
                )
                return "已重新送出申請"

        await self.user_module_access_repo.create(
            {
                "user_id": user.id,
                "module_id": module.id,
                "status": ModuleAccessStatus.PENDING.value,
            }
        )

        return "申請已送出"
