from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_role import UserRole  # <--- Model 在這裡引入
from app.repositories.base import BaseRepository


class UserRoleRepository(BaseRepository[UserRole]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=UserRole, db=db)

    async def get_by_name(self, name: str) -> UserRole | None:
        stmt = select(self.model).where(self.model.name == name)
        result = await self.db.execute(stmt)
        return result.scalars().first()
