from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.models import ChatRoomMember
from app.shared.base_repository import BaseRepository


class ChatRoomMemberRepository(BaseRepository[ChatRoomMember]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ChatRoomMember, db=db)

    async def get_by_room_and_user(self, room_id: int, user_id: int) -> ChatRoomMember | None:
        stmt = select(ChatRoomMember).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.user_id == user_id,
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def is_display_name_taken(self, room_id: int, display_name: str, exclude_user_id: int) -> bool:
        """檢查 display_name 在這個房間是否已被別人使用（排除自己）。"""
        stmt = select(ChatRoomMember.id).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.display_name == display_name,
            ChatRoomMember.user_id != exclude_user_id,
        )
        return (await self.db.execute(stmt)).scalars().first() is not None

    async def list_by_room(self, room_id: int) -> list[ChatRoomMember]:
        """房間成員清單：未封鎖排前面，同組內依加入時間排序。"""
        stmt = (
            select(ChatRoomMember)
            .where(ChatRoomMember.room_id == room_id)
            .order_by(ChatRoomMember.banned_at.is_not(None), ChatRoomMember.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def count_members_by_room_ids(self, room_ids: list[int]) -> dict[int, int]:
        """批次查詢多個房間的成員數，避免房間列表逐一查詢造成 N+1。"""
        if not room_ids:
            return {}
        stmt = (
            select(ChatRoomMember.room_id, func.count(ChatRoomMember.id))
            .where(ChatRoomMember.room_id.in_(room_ids))
            .group_by(ChatRoomMember.room_id)
        )
        result = await self.db.execute(stmt)
        return {room_id: count for room_id, count in result.all()}

    async def map_display_names_by_user_ids(self, room_id: int, user_ids: list[int]) -> dict[int, str | None]:
        """批次查詢同一房間內多個使用者目前的顯示名稱，避免訊息列表逐筆查詢造成 N+1。"""
        if not user_ids:
            return {}
        unique_ids = list(dict.fromkeys(user_ids))
        stmt = select(ChatRoomMember.user_id, ChatRoomMember.display_name).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.user_id.in_(unique_ids),
        )
        result = await self.db.execute(stmt)
        return {user_id: display_name for user_id, display_name in result.all()}
