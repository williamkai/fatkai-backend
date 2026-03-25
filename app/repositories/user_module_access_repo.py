from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.core.constants import ModuleAccessStatus
from app.models import SystemModule, User, UserModuleAccess
from app.repositories.base import BaseRepository


class UserModuleAccessRepository(BaseRepository[UserModuleAccess]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserModuleAccess, db=db)

    async def get_record(self, user_id: int, module_id: int) -> UserModuleAccess | None:
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.module_id == module_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_access_records(
        self,
        keyword: str | None = None,
        module_code: str | None = None,
        status: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict[str, Any]:
        """
        後台專用的多功能搜尋。
        有過濾條件時用 contains_eager（搭配顯式 join），
        無過濾條件時用 joinedload，避免雙重 JOIN。
        """
        stmt = select(self.model)

        if module_code:
            stmt = stmt.join(UserModuleAccess.module)
            stmt = stmt.options(contains_eager(UserModuleAccess.module))
            stmt = stmt.where(SystemModule.code == module_code)
        else:
            stmt = stmt.options(joinedload(UserModuleAccess.module))

        if status:
            stmt = stmt.where(self.model.status == status)

        if keyword:
            stmt = stmt.join(UserModuleAccess.user)
            stmt = stmt.options(contains_eager(UserModuleAccess.user))
            stmt = stmt.where(User.email.ilike(f"%{keyword}%") | User.username.ilike(f"%{keyword}%"))
        else:
            stmt = stmt.options(joinedload(UserModuleAccess.user))

        stmt = stmt.order_by(
            desc(self.model.status == ModuleAccessStatus.PENDING),
            desc(self.model.updated_at),
        )

        return await self.get_with_pagination_query(stmt, page, per_page)
