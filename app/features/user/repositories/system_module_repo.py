from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.models import SystemModule
from app.shared.base_repository import BaseRepository
from app.shared.constants import ModuleCode


class SystemModuleRepository(BaseRepository[SystemModule]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=SystemModule, db=db)

    async def get_by_codes(self, codes: frozenset[ModuleCode]) -> list[SystemModule]:
        """批次查詢指定 code 的模組（避免 N+1）；不看 is_active。

        is_active 是暫時性的維護開關（ADR-0010），可用性由 require_module 在請求時判斷；
        預設授權依目錄發放，維護期間註冊的使用者重新啟用後才不會缺授權。
        """
        stmt = select(self.model).where(self.model.code.in_(list(codes)))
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
