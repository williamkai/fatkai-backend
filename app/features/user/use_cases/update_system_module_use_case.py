from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.schemas.admin_schema import SystemModuleRead, SystemModuleUpdate
from app.features.user.services import AdminService, ModuleAvailabilityService


class UpdateSystemModuleUseCase:
    """
    協調 SystemModule 更新與 Redis 全域停用集合（fail-closed）：
    停用時先寫 Redis 再 commit；啟用時 commit 成功後才移除，任一步失敗都不會讓停用中的模組被放行。
    """

    def __init__(
        self,
        session: AsyncSession,
        admin_service: AdminService,
        module_availability_service: ModuleAvailabilityService,
    ) -> None:
        self.session = session
        self.admin_service = admin_service
        self.module_availability_service = module_availability_service

    async def execute(self, module_id: int, obj_in: SystemModuleUpdate) -> SystemModuleRead:
        module = await self.admin_service._update_module_uncommitted(module_id, obj_in)
        result = SystemModuleRead.model_validate(module)  # commit 前建立 DTO，避免讀取已過期的 ORM 屬性
        if not result.is_active:
            await self.module_availability_service.set_disabled(result.code, disabled=True)
        await self.session.commit()
        if result.is_active:
            await self.module_availability_service.set_disabled(result.code, disabled=False)
        return result
