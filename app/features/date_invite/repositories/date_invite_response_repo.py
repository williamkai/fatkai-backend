from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.models import DateInviteResponse
from app.shared.base_repository import BaseRepository


class DateInviteResponseRepository(BaseRepository[DateInviteResponse]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateInviteResponse, db=db)

    async def get_by_guest(self, guest_id: int) -> DateInviteResponse | None:
        stmt = select(DateInviteResponse).where(DateInviteResponse.guest_id == guest_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def upsert_for_guest(self, guest_id: int, data: dict[str, Any]) -> DateInviteResponse:
        """單一 guest 對應一筆回覆（unique constraint），存在則覆蓋、不存在則新建。"""
        existing = await self.get_by_guest(guest_id)
        if existing:
            return await self.update_instance(existing, data)
        return await self.create({**data, "guest_id": guest_id})
