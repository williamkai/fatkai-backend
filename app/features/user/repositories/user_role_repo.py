from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.models import UserRole
from app.shared.base_repository import BaseRepository
from app.shared.constants import RoleName


class UserRoleRepository(BaseRepository[UserRole]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserRole, db=db)

    async def get_by_name(self, name: str) -> UserRole | None:
        stmt = select(self.model).where(self.model.name == name)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def clear_default_flags(self) -> None:
        """清除所有角色的 is_default 標記（切換預設角色前呼叫）。"""
        stmt = update(self.model).where(self.model.is_default.is_(True)).values(is_default=False)
        await self.db.execute(stmt)

    async def get_default_role(self) -> UserRole | None:
        """取得註冊預設角色；多筆 legacy default 時優先 user。"""
        prefer_user = case((self.model.name == RoleName.USER, 0), else_=1)
        stmt = select(self.model).where(self.model.is_default.is_(True)).order_by(prefer_user, self.model.id)
        result = await self.db.execute(stmt)
        return result.scalars().first()
