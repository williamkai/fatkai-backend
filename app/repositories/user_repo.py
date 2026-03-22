# app/repositories/user_repo.py
from typing import Any

from sqlalchemy import delete, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models import User, UserModuleAccess
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=User, db=db)

    async def get_by_uuid(self, uuid: str) -> User | None:
        """覆寫 BaseRepository 版本，補上完整的 eager loading 避免 N+1 查詢。"""
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),
                selectinload(self.model.profile),
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.user_uuid == uuid)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(self.model).options(joinedload(self.model.role)).where(self.model.email == email)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),  # 載入角色
                selectinload(self.model.profile),  # 載入個資 (nickname 在這)
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.username == username)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_users(
        self, page: int, per_page: int, keyword: str | None, is_active: bool | None, role_id: int | None = None
    ) -> dict[str, Any]:
        """
        [Admin] 取得所有使用者列表 (含分頁與 所有關聯資料預加載)
        """
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),  # 1. 載入角色 (Many-to-One 適合 joinedload)
                selectinload(self.model.profile),  # 2. 載入個資 (One-to-One 適合 selectinload)
                # 3. 載入模組權限 (One-to-Many 適合 selectinload)
                #    並進一步載入 module 本身，這樣 Schema 的 module_name 才拿得到值
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .order_by(desc(self.model.created_at))
        )
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(or_(self.model.username.ilike(pattern), self.model.email.ilike(pattern)))
        if is_active is not None:
            stmt = stmt.where(self.model.is_active == is_active)
        if role_id is not None:
            stmt = stmt.where(self.model.role_id == role_id)
        return await self.get_with_pagination_query(stmt, page, per_page)

    async def delete_inactive_users_created_before(self, cutoff) -> int:
        """刪除非啟用帳號：created_at 早於 cutoff 的資料，避免未驗證帳號堆積。"""
        stmt = delete(self.model).where(self.model.is_active.is_(False)).where(self.model.created_at < cutoff)
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return int(result.rowcount or 0)
