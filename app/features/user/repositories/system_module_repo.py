from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.models import SystemModule
from app.shared.base_repository import BaseRepository
from app.shared.constants import ModuleCode


class SystemModuleRepository(BaseRepository[SystemModule]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=SystemModule, db=db)

    async def get_active_by_codes(self, codes: frozenset[ModuleCode]) -> list[SystemModule]:
        """批次查詢指定 code 且 is_active=True 的模組（避免 N+1）"""
        stmt = select(self.model).where(
            self.model.code.in_(list(codes)),
            self.model.is_active.is_(True),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_code(self, code: ModuleCode) -> SystemModule | None:
        stmt = select(self.model).where(self.model.code == code)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_active(self) -> Sequence[SystemModule]:
        stmt = select(self.model).where(self.model.is_active.is_(True))
        result = await self.db.execute(stmt)
        return result.scalars().all()
