# app/repositories/user_repo.py
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import joinedload  # 👈 引入這個

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, db):
        super().__init__(model=User, db=db)

    async def get_by_email(self, email: str) -> User | None:
        # 🔥 [優化] 預先載入 (Eager Loading) Role
        # 這樣你的 Service 層讀取 user.role 時就不會產生額外的 SQL
        stmt = (
            select(self.model)
            .options(joinedload(self.model.role))
            .where(self.model.email == email)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        stmt = (
            select(self.model)
            .options(joinedload(self.model.role))
            .where(self.model.username == username)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_users(self, page: int, size: int) -> dict[str, Any]:
        """
        [Admin] 取得所有使用者列表 (含分頁與 Role 預加載)
        """
        stmt = (
            select(self.model)
            .options(joinedload(self.model.role))  # 🔥 預先載入角色資訊
            .order_by(desc(self.model.created_at))  # 依照建立時間倒序
        )
        return await self.get_with_pagination_query(stmt, page, size)
