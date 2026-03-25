from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email_verification_token import EmailVerificationToken
from app.repositories.base import BaseRepository


class EmailVerificationTokenRepository(BaseRepository[EmailVerificationToken]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=EmailVerificationToken, db=db)

    async def get_by_token_hash(self, token_hash: str) -> EmailVerificationToken | None:
        """不限制狀態：用於 service 判斷 token 是否已使用/撤銷/過期。"""
        stmt = select(self.model).where(self.model.token_hash == token_hash)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def revoke_tokens_for_user(self, user_id: int, revoked_at: datetime | None = None) -> int:
        """撤銷該 user 的所有未使用 token（例如 resend）。"""
        if revoked_at is None:
            revoked_at = datetime.now(UTC)

        stmt = (
            update(self.model)
            .where(self.model.user_id == user_id)
            .where(self.model.used_at.is_(None))
            .where(self.model.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return int(result.rowcount or 0)

    async def mark_token_used(self, token_id: int, used_at: datetime | None = None) -> None:
        """標記 token 已使用（成功驗證）。"""
        if used_at is None:
            used_at = datetime.now(UTC)

        await self.update(record_id=token_id, obj_in={"used_at": used_at})

    async def delete_expired_unused_tokens(self, now: datetime | None = None) -> int:
        """刪除已過期且未使用的 token，避免 DB 堆積。"""
        if now is None:
            now = datetime.now(UTC)

        stmt = delete(self.model).where(self.model.expires_at <= now).where(self.model.used_at.is_(None))
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return int(result.rowcount or 0)
