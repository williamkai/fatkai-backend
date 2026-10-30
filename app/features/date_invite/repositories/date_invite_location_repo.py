from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.models import DateInviteLocation
from app.shared.base_repository import BaseRepository


class DateInviteLocationRepository(BaseRepository[DateInviteLocation]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateInviteLocation, db=db)

    async def list_by_invite(self, invite_id: int) -> Sequence[DateInviteLocation]:
        stmt = (
            select(DateInviteLocation)
            .where(DateInviteLocation.invite_id == invite_id)
            .order_by(DateInviteLocation.sort_order, DateInviteLocation.id)
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def get_by_invite_and_id(self, invite_id: int, invite_location_id: int) -> DateInviteLocation | None:
        """驗證候選地點確實屬於該任務（防止跨任務傳入 location_id）。"""
        stmt = select(DateInviteLocation).where(
            DateInviteLocation.id == invite_location_id,
            DateInviteLocation.invite_id == invite_id,
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def reorder(self, invite_id: int, ordered_ids: list[int]) -> None:
        """依傳入順序整批覆寫 sort_order；呼叫端須先驗證 ordered_ids 與該任務底下候選地點 id 集合完全一致。"""
        for sort_order, invite_location_id in enumerate(ordered_ids):
            await self.db.execute(
                update(DateInviteLocation)
                .where(DateInviteLocation.id == invite_location_id, DateInviteLocation.invite_id == invite_id)
                .values(sort_order=sort_order)
            )
        await self._save_to_db()

    async def mark_finalized(self, invite_id: int, invite_location_id: int, location_snapshot: dict[str, Any]) -> None:
        """定案地點：先清除該任務底下舊的 is_finalized（含快照），再標記新的一筆並保存地點快照。
        分兩個 UPDATE 依序執行，避免 partial unique index 在同一筆語句內短暫衝突。
        """
        await self.db.execute(
            update(DateInviteLocation)
            .where(DateInviteLocation.invite_id == invite_id, DateInviteLocation.is_finalized.is_(True))
            .values(is_finalized=False, location_snapshot=None)
        )
        await self.db.execute(
            update(DateInviteLocation)
            .where(DateInviteLocation.id == invite_location_id, DateInviteLocation.invite_id == invite_id)
            .values(is_finalized=True, location_snapshot=location_snapshot)
        )
        await self._save_to_db()
