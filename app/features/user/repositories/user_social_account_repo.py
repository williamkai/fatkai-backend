from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.features.user.models.user_social_account import UserSocialAccount
from app.shared.base_repository import BaseRepository


class UserSocialAccountRepository(BaseRepository[UserSocialAccount]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserSocialAccount, db=db)

    async def get_by_provider(
        self,
        provider: str,
        provider_id: str,
    ) -> UserSocialAccount | None:
        """查詢特定供應商的綁定記錄，同時 JOIN 載入 user（避免後續額外查詢）"""
        stmt = (
            select(self.model)
            .where(
                self.model.provider == provider,
                self.model.provider_id == provider_id,
            )
            .options(joinedload(self.model.user))
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def create_social_account(
        self,
        user_id: int,
        provider: str,
        provider_id: str,
        email: str | None = None,
    ) -> UserSocialAccount:
        """建立第三方登入綁定記錄"""
        return await self.create(
            {
                "user_id": user_id,
                "provider": provider,
                "provider_id": provider_id,
                "email": email,
            }
        )
