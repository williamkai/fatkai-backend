from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.models import ChatRoom
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class ChatRoomRepository(BaseRepository[ChatRoom]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ChatRoom, db=db)

    async def list_rooms(self, page: int = 1, per_page: int = 20) -> PaginationResult[ChatRoom]:
        stmt = select(ChatRoom).order_by(desc(ChatRoom.created_at))
        stmt = self._filter_not_deleted(stmt)
        return await self._paginate(stmt, page=page, per_page=per_page)
