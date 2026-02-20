from sqlalchemy import select

from app.models.system_module import SystemModule
from app.repositories.base import BaseRepository


class SystemModuleRepository(BaseRepository[SystemModule]):
    def __init__(self, db):
        super().__init__(model=SystemModule, db=db)

    async def get_by_code(self, code: str) -> SystemModule | None:
        stmt = select(self.model).where(self.model.code == code)
        result = await self.db.execute(stmt)
        return result.scalars().first()

