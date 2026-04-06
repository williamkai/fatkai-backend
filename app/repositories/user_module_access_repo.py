from collections.abc import Sequence

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.core.constants import ModuleAccessStatus
from app.core.types import PaginationResult
from app.models import SystemModule, User, UserModuleAccess
from app.repositories.base import BaseRepository


class UserModuleAccessRepository(BaseRepository[UserModuleAccess]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserModuleAccess, db=db)

    async def get_records_by_user_id(self, user_id: int) -> Sequence[UserModuleAccess]:
        stmt = select(self.model).where(self.model.user_id == user_id)
        # API 序列化需要 username/email，確保 user 關聯已 eager load
        stmt = stmt.options(joinedload(UserModuleAccess.user), joinedload(UserModuleAccess.module))
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def get_record(self, user_id: int, module_id: int) -> UserModuleAccess | None:
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.module_id == module_id)
        # 回傳給 API 序列化時需要 username/email；避免懶載入 user 關聯導致 MissingGreenlet
        stmt = stmt.options(joinedload(UserModuleAccess.user))
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_access_records(
        self,
        keyword: str | None = None,
        module_code: str | None = None,
        status: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[UserModuleAccess]:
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
        raw_pagination = await self.get_with_pagination_query(stmt, page, per_page)

        return PaginationResult[UserModuleAccess](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )
