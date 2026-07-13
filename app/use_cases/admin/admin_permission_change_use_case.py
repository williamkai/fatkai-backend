from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    UserModuleAccessRead,
    UserReadAdmin,
    UserUpdateAdmin,
)
from app.features.user.services import AdminService


class AdminPermissionChangeUseCase:
    """協調 AdminService（user feature 權限寫入）與 PermissionEpochService（auth Redis 同步）。"""

    def __init__(
        self,
        admin_service: AdminService,
        permission_epoch_service: PermissionEpochService,
    ) -> None:
        self.admin_service = admin_service
        self.permission_epoch_service = permission_epoch_service

    async def update_user_status(self, user_id: int, obj_in: UserUpdateAdmin) -> UserReadAdmin:
        result, new_epoch = await self.admin_service.update_user_status(user_id, obj_in)
        if new_epoch is not None:
            await self.permission_epoch_service.set_redis_epoch(user_id, new_epoch)
        return result

    async def grant_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service.grant_module_access(user_id, obj_in)
        if new_epoch is not None:
            await self.permission_epoch_service.set_redis_epoch(user_id, new_epoch)
        return result

    async def revoke_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service.revoke_module_access(user_id, obj_in)
        if new_epoch is not None:
            await self.permission_epoch_service.set_redis_epoch(user_id, new_epoch)
        return result
