# app/repositories/user_profile_repo.py
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.base_repository import BaseRepository
from app.features.user.models.user_profile import UserProfile


class UserProfileRepository(BaseRepository[UserProfile]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserProfile, db=db)

    async def get_by_user_id(self, user_id: int) -> UserProfile | None:
        """透過 User ID 查找 Profile"""
        stmt = select(self.model).where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def upsert(self, user_id: int, data: dict[str, Any]) -> UserProfile:
        """
        [Upsert 核心邏輯]
        如果 Profile 存在 -> 更新
        如果 Profile 不存在 -> 新增
        """
        profile = await self.get_by_user_id(user_id)

        if profile:
            for key, value in data.items():
                setattr(profile, key, value)
        else:
            profile = self.model(user_id=user_id, **data)
            self.db.add(profile)

        await self._save_to_db()
        await self.db.refresh(profile)
        return profile
