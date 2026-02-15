# app/repositories/user_repo.py
from sqlalchemy import select

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    async def get_by_email(self, email: str) -> User | None:
        # 這裡我們使用 joinedload 預先載入 role，因為登入後通常會需要檢查角色
        # 但為了效能，單純登入驗證可以先不載入，等需要時再查。
        # 這裡示範最基礎的查詢
        stmt = select(self.model).where(self.model.email == email)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        stmt = select(self.model).where(self.model.username == username)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_uuid(self, uuid: str) -> User | None:
        stmt = select(self.model).where(self.model.uuid == uuid)
        result = await self.db.execute(stmt)
        return result.scalars().first()
