from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.features.date_invite.models import DateInvite, DateInviteGuest, DateInviteLocation
from app.shared.base_repository import BaseRepository


class DateInviteGuestRepository(BaseRepository[DateInviteGuest]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateInviteGuest, db=db)

    async def get_by_token(self, token: str) -> DateInviteGuest | None:
        """訪客端唯一入口：依 token 查詢，一次預載任務、候選地點與自己的回覆。"""
        stmt = (
            select(DateInviteGuest)
            .where(DateInviteGuest.token == token)
            .options(
                joinedload(DateInviteGuest.invite)
                .joinedload(DateInvite.locations)
                .joinedload(DateInviteLocation.location),
                joinedload(DateInviteGuest.response),
            )
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_invite_and_id(self, invite_id: int, guest_id: int) -> DateInviteGuest | None:
        """驗證受邀者確實屬於該任務（防止跨任務刪除）。"""
        stmt = select(DateInviteGuest).where(
            DateInviteGuest.id == guest_id,
            DateInviteGuest.invite_id == invite_id,
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()
