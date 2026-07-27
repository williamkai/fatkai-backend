from sqlalchemy.ext.asyncio import AsyncSession

from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    UserModuleAccessRead,
    UserReadAdmin,
    UserUpdateAdmin,
)
from app.features.user.services import AdminService


class AdminPermissionChangeUseCase:
    """協調權限變更與 Redis epoch 的 fail-closed 發布。"""

    def __init__(
        self,
        session: AsyncSession,
        admin_service: AdminService,
        permission_epoch_service: PermissionEpochService,
    ) -> None:
        self.session = session
        self.admin_service = admin_service
        self.permission_epoch_service = permission_epoch_service

    async def update_user_status(self, user_id: int, obj_in: UserUpdateAdmin) -> UserReadAdmin:
        result, new_epoch = await self.admin_service._update_user_status_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def grant_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service._grant_module_access_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def revoke_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service._revoke_module_access_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def _commit_with_epoch(self, user_id: int, new_epoch: int | None) -> None:
        if new_epoch is None:
            await self.session.commit()
            return

        await self.permission_epoch_service.prepublish_epoch(user_id, new_epoch)
        await self.session.commit()
        await self.permission_epoch_service.repair_epoch(user_id, new_epoch)
