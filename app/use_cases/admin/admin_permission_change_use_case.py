from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppExceptionError, EpochSyncError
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
        user, new_epoch = await self.admin_service._update_user_status_uncommitted(user_id, obj_in)
        result = UserReadAdmin.model_validate(user)  # commit 前建立 DTO，避免讀取已過期的 ORM 屬性
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def grant_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        access, new_epoch = await self.admin_service._grant_module_access_uncommitted(user_id, obj_in)
        result = UserModuleAccessRead.model_validate(access)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def revoke_module_access(self, user_id: int, obj_in: ModuleAccessInput) -> UserModuleAccessRead:
        access, new_epoch = await self.admin_service._revoke_module_access_uncommitted(user_id, obj_in)
        result = UserModuleAccessRead.model_validate(access)
        await self._commit_with_epoch(user_id, new_epoch)
        return result

    async def grant_module_access_bulk(self, obj_in: ModuleAccessBulkGrantInput) -> ModuleAccessBulkGrantResult:
        """對每個目標使用者呼叫 grant_module_access_uncommitted（僅 flush，不各自 commit），
        整批僅在最後 commit 一次；epoch prepublish 於 commit 前逐一發布、repair 於 commit 後逐一補齊，
        維持 fail-closed 語意。單一使用者的預期業務例外（AppExceptionError）計入 failed_count，
        繼續處理下一位、不中止整批操作；請求中不存在的 id 同樣計入 failed_count；非預期例外則直接往外拋出，不吞掉。"""
        requested_user_ids = list(dict.fromkeys(obj_in.user_ids))
        target_user_ids = await self.admin_service.get_target_user_ids_for_bulk_grant(requested_user_ids)
        module_input = ModuleAccessInput(module_code=obj_in.module_code)

        granted_count = 0
        already_active_count = 0
        # 請求的 id 不存在也算失敗，避免 Admin 輸入錯誤 id 時被靜默略過
        failed_count = len(requested_user_ids) - len(target_user_ids)
        pending_epochs: list[tuple[int, int]] = []

        for user_id in target_user_ids:
            try:
                # grant_module_access_uncommitted 對「已是 ACTIVE」的 no-op 情況固定回傳 new_epoch=None
                # （其餘每一條建立/更新路徑都會呼叫 increment_permission_epoch，恆回傳 int），故不必
                # 額外呼叫 get_user_access_records 重查一次是否已啟用，避免每位使用者多打 2 次查詢。
                _, new_epoch = await self.admin_service._grant_module_access_uncommitted(user_id, module_input)
                was_active = new_epoch is None
            except AppExceptionError as error:
                failed_count += 1
                logger.bind(
                    user_id=user_id,
                    module_code=obj_in.module_code.value,
                    exception=type(error).__name__,
                ).warning("批量開通模組時，單一使用者處理失敗，略過並繼續處理下一位")
                continue

            if new_epoch is not None:
                pending_epochs.append((user_id, new_epoch))
            if was_active:
                already_active_count += 1
            else:
                granted_count += 1

        await self._commit_bulk_with_epochs(pending_epochs)

        return ModuleAccessBulkGrantResult(
            granted_count=granted_count,
            already_active_count=already_active_count,
            failed_count=failed_count,
            total_user_count=len(requested_user_ids),
        )

    async def _commit_with_epoch(self, user_id: int, new_epoch: int | None) -> None:
        if new_epoch is None:
            await self.session.commit()
            return

        await self.permission_epoch_service.prepublish_epoch(user_id, new_epoch)
        await self.session.commit()
        await self.permission_epoch_service.repair_epoch(user_id, new_epoch)

    async def _commit_bulk_with_epochs(self, pending_epochs: list[tuple[int, int]]) -> None:
        """整批僅一次 commit：commit 前逐一 prepublish 每位使用者的新 epoch（fail-closed），
        commit 後逐一 repair 補上無 TTL 的最終值。"""
        for user_id, new_epoch in pending_epochs:
            await self.permission_epoch_service.prepublish_epoch(user_id, new_epoch)

        await self.session.commit()

        for user_id, new_epoch in pending_epochs:
            try:
                await self.permission_epoch_service.repair_epoch(user_id, new_epoch)
            except EpochSyncError:
                logger.bind(user_id=user_id, new_epoch=new_epoch).warning(
                    "批量開通已成功 commit，但單一使用者的 repair_epoch 失敗，"
                    "該使用者的 Redis epoch 將在 60 秒 TTL 到期後由 Cache-Aside 自動回填 DB 真實值"
                )
