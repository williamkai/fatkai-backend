# app/repositories/user_repo.py
from datetime import datetime
from typing import Any

from sqlalchemy import delete, desc, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.exceptions import NotFoundError
from app.core.types import PaginationResult
from app.models import User, UserModuleAccess, UserProfile
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=User, db=db)

    async def get_by_uuid(self, record_uuid: str) -> User:
        """覆寫 BaseRepository 版本，補上完整的 eager loading 避免 N+1 查詢。"""
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),
                selectinload(self.model.profile),
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.user_uuid == record_uuid)
        )
        result = await self.db.execute(stmt)
        user = result.scalars().first()
        if user is None:
            raise NotFoundError(message="使用者不存在")
        return user

    async def get_full_by_id(self, user_id: int) -> User:
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),
                selectinload(self.model.profile),
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.id == user_id)
        )

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if user is None:
            raise NotFoundError(message="使用者不存在")

        return user

    async def get_with_module_access_by_id(self, user_id: int) -> User:
        stmt = (
            select(self.model)
            .options(
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.id == user_id)
        )

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if not user:
            raise NotFoundError(message="使用者不存在")

        return user

    async def get_with_profile_by_id(self, user_id: int) -> User:
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.profile),
            )
            .where(self.model.id == user_id)
        )

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if not user:
            raise NotFoundError(message="使用者不存在")

        return user

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(self.model).options(joinedload(self.model.role)).where(self.model.email == email)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),
                selectinload(self.model.profile),
                selectinload(self.model.module_access).joinedload(UserModuleAccess.module),
            )
            .where(self.model.username == username)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_users(
        self, page: int, per_page: int, keyword: str | None, is_active: bool | None, role_id: int | None = None
    ) -> PaginationResult[User]:  # PaginationResult[User]
        """
        [Admin] 取得所有使用者列表 (含分頁與 所有關聯資料預加載)
        """
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.role),
                selectinload(self.model.profile),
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
        raw_pagination = await self.get_with_pagination_query(stmt, page, per_page)
        return PaginationResult[User](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )

    async def update_profile(self, user_id: int, profile_data: dict[str, Any]) -> User | None:
        user = await self.get_with_profile_by_id(user_id)
        if not user:
            raise NotFoundError(message="使用者不存在")

        if not profile_data:
            return user

        if user.profile:
            for key, value in profile_data.items():
                setattr(user.profile, key, value)
            await self._save_to_db(instances=user.profile)
        else:
            new_profile = UserProfile(user_id=user.id, **profile_data)
            await self._save_to_db(instances=new_profile)
            user.profile = new_profile
        await self.refresh(user)
        return user

    async def delete_inactive_users_created_before(self, cutoff: datetime) -> int:
        """刪除非啟用帳號：created_at 早於 cutoff 的資料，避免未驗證帳號堆積。"""
        stmt = delete(self.model).where(self.model.is_active.is_(False)).where(self.model.created_at < cutoff)
        result: CursorResult = await self.db.execute(stmt)  # type: ignore[assignment]
        await self._save_to_db()
        return int(result.rowcount or 0)
