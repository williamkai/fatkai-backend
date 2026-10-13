from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.notification.models import PushSubscription
from app.shared.base_repository import BaseRepository


class PushSubscriptionRepository(BaseRepository[PushSubscription]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=PushSubscription, db=db)

    async def get_by_endpoint(self, endpoint: str) -> PushSubscription | None:
        stmt = select(PushSubscription).where(PushSubscription.endpoint == endpoint)
        return (await self.db.execute(stmt)).scalars().first()

    async def list_by_user_ids(self, user_ids: list[int]) -> list[PushSubscription]:
        if not user_ids:
            return []
        stmt = select(PushSubscription).where(PushSubscription.user_id.in_(user_ids))
        return list((await self.db.execute(stmt)).scalars().all())

    async def prune_oldest_beyond_limit(self, user_id: int, keep: int) -> None:
        """只保留該使用者最新的 keep 筆訂閱，其餘淘汰；僅 flush，由 Service commit。"""
        stale_ids = (
            select(PushSubscription.id)
            .where(PushSubscription.user_id == user_id)
            .order_by(PushSubscription.created_at.desc(), PushSubscription.id.desc())
            .offset(keep)
        )
        await self.db.execute(delete(PushSubscription).where(PushSubscription.id.in_(stale_ids)))
        await self.db.flush()

    async def delete_by_owner_and_endpoint(self, user_id: int, endpoint: str) -> bool:
        """owner-scoped 刪除：endpoint 不屬於該使用者時視同不存在，不對外洩漏其他人的訂閱狀態。"""
        stmt = delete(PushSubscription).where(
            PushSubscription.user_id == user_id,
            PushSubscription.endpoint == endpoint,
        )
        result: CursorResult = await self.db.execute(stmt)  # type: ignore[assignment]
        await self._save_to_db()
        self.db.expire_all()
        return result.rowcount > 0
