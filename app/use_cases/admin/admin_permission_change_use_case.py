from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.schemas.admin_schema import (
    ModuleAccessBulkGrantInput,
    ModuleAccessBulkGrantResult,
    ModuleAccessInput,
    UserModuleAccessRead,
    UserReadAdmin,
    UserUpdateAdmin,
)
from app.features.user.services import AdminService
from app.shared.constants import ModuleAccessStatus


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
        result, new_epoch = await self.admin_service.update_user_status_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def grant_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service.grant_module_access_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def revoke_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        result, new_epoch = await self.admin_service.revoke_module_access_uncommitted(user_id, obj_in)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def grant_module_access_bulk(self, obj_in: ModuleAccessBulkGrantInput) -> ModuleAccessBulkGrantResult:
        """對每個目標使用者重用單筆 grant_module_access（各自獨立 commit + epoch prepublish/repair），
        不做成單一 transaction 批次寫入——單一使用者失敗需要另外設計 savepoint/rollback 才能不拖垮
        整批，這裡刻意保持簡單：失敗的使用者記入 failed_count，繼續處理下一位，不中止整批操作。"""
        target_user_ids = await self.admin_service.get_target_user_ids_for_bulk_grant(obj_in.user_ids)
        module_input = ModuleAccessInput(module_code=obj_in.module_code)

        granted_count = 0
        already_active_count = 0
        failed_count = 0

        for user_id in target_user_ids:
            try:
                existing_records = await self.admin_service.get_user_access_records(user_id)
                was_active = any(
                    r.module_code == obj_in.module_code and r.status == ModuleAccessStatus.ACTIVE
                    for r in existing_records
                )
                await self.grant_module_access(user_id, module_input)
            except Exception as error:
                failed_count += 1
                logger.bind(
                    user_id=user_id,
                    module_code=obj_in.module_code.value,
                    exception=type(error).__name__,
                ).warning("批量開通模組時，單一使用者處理失敗，略過並繼續處理下一位")
                continue

            if was_active:
                already_active_count += 1
            else:
                granted_count += 1

        return ModuleAccessBulkGrantResult(
            granted_count=granted_count,
            already_active_count=already_active_count,
            failed_count=failed_count,
            total_user_count=len(target_user_ids),
        )

    async def _commit_with_epoch(self, user_id: int, new_epoch: int | None) -> None:
        if new_epoch is None:
            await self.session.commit()
            return

        await self.permission_epoch_service.prepublish_epoch(user_id, new_epoch)
        await self.session.commit()
        await self.permission_epoch_service.repair_epoch(user_id, new_epoch)
