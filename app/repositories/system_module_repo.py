from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.system_module import SystemModule
from app.repositories.base import BaseRepository


class SystemModuleRepository(BaseRepository[SystemModule]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=SystemModule, db=db)

    async def get_by_code(self, code: str) -> SystemModule | None:
        stmt = select(self.model).where(self.model.code == code)
        result = await self.db.execute(stmt)
        return result.scalars().first()
