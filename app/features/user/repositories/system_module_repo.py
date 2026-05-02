from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.constants import ModuleCode
from app.shared.base_repository import BaseRepository
from app.features.user.models.system_module import SystemModule


class SystemModuleRepository(BaseRepository[SystemModule]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=SystemModule, db=db)

    async def get_by_code(self, code: ModuleCode) -> SystemModule | None:
        stmt = select(self.model).where(self.model.code == code)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_active(self) -> Sequence[SystemModule]:
        stmt = select(self.model).where(self.model.is_active.is_(True))
        result = await self.db.execute(stmt)
        return result.scalars().all()
