from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.base_repository import BaseRepository
from app.features.user.models.user_role import UserRole


class UserRoleRepository(BaseRepository[UserRole]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserRole, db=db)

    async def get_by_name(self, name: str) -> UserRole | None:
        stmt = select(self.model).where(self.model.name == name)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_default_role(self) -> UserRole | None:
        stmt = select(self.model).where(self.model.is_default.is_(True))
        result = await self.db.execute(stmt)
        return result.scalars().first()
