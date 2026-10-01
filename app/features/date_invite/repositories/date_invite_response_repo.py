from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.models import DateInviteResponse
from app.features.date_invite.types import GuestResponsePayload
from app.shared.base_repository import BaseRepository


class DateInviteResponseRepository(BaseRepository[DateInviteResponse]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateInviteResponse, db=db)

    async def get_by_guest(self, guest_id: int) -> DateInviteResponse | None:
        stmt = select(DateInviteResponse).where(DateInviteResponse.guest_id == guest_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def exists_by_selected_location(self, invite_location_id: int) -> bool:
        """是否已有訪客選擇這個候選地點；移除候選地點前用來避免悄悄清空訪客已送出的回覆。"""
        stmt = (
            select(DateInviteResponse.id).where(DateInviteResponse.selected_location_id == invite_location_id).limit(1)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def upsert_for_guest(self, guest_id: int, data: GuestResponsePayload) -> DateInviteResponse:
        """單一 guest 對應一筆回覆（unique constraint），存在則覆蓋、不存在則新建。"""
        existing = await self.get_by_guest(guest_id)
        if existing:
            return await self.update_instance(existing, dict(data))
        return await self.create({**data, "guest_id": guest_id})
