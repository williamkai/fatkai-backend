from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.models import ChatRoom, ChatRoomMember
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class ChatRoomMemberRepository(BaseRepository[ChatRoomMember]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ChatRoomMember, db=db)

    async def get_by_room_and_user(self, room_id: int, user_id: int) -> ChatRoomMember | None:
        stmt = select(ChatRoomMember).where(
            ChatRoomMember.room_id == room_id,
            ChatRoomMember.user_id == user_id,
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def list_active_user_ids(self, room_id: int, user_ids: set[int]) -> set[int]:
        """批次找出仍是有效成員（未封鎖，且聊天室未刪除）的使用者，供即時投遞前重驗資格用。"""
        if not user_ids:
            return set()
        stmt = (
            select(ChatRoomMember.user_id)
            .join(ChatRoom, ChatRoom.id == ChatRoomMember.room_id)
            .where(
                ChatRoomMember.room_id == room_id,
                ChatRoomMember.user_id.in_(user_ids),
                ChatRoomMember.banned_at.is_(None),
                ChatRoom.deleted_at.is_(None),
            )
        )
        return set((await self.db.execute(stmt)).scalars().all())

    async def is_display_name_taken(self, room_id: int, display_name: str, exclude_user_id: int) -> bool:
        """檢查 display_name 在這個房間是否已被別人使用（排除自己）。"""
        stmt = select(ChatRoomMember.id).where(
            ChatRoomMember.room_id == room_id,
            func.lower(ChatRoomMember.display_name) == display_name.lower(),  # 不分大小寫，防冒名
            ChatRoomMember.user_id != exclude_user_id,
        )
        return (await self.db.execute(stmt)).scalars().first() is not None

    async def list_by_room(self, room_id: int) -> list[ChatRoomMember]:
        """房間全部成員（未分頁）；只供離線推播 Use Case 使用，對外成員清單請用 paginate_by_room。"""
        stmt = (
            select(ChatRoomMember)
            .where(ChatRoomMember.room_id == room_id)
            .order_by(ChatRoomMember.banned_at.is_not(None), ChatRoomMember.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def paginate_by_room(
        self, room_id: int, *, include_banned: bool, page: int, per_page: int
    ) -> PaginationResult[ChatRoomMember]:
        """房間成員分頁：未封鎖排前面，同組內依加入時間與 id 穩定排序；一般成員在 query 層就排除已封鎖成員。"""
        conditions = [ChatRoomMember.room_id == room_id]
        if not include_banned:
            conditions.append(ChatRoomMember.banned_at.is_(None))
        stmt = (
            select(ChatRoomMember)
            .where(*conditions)
            .order_by(ChatRoomMember.banned_at.is_not(None), ChatRoomMember.created_at.asc(), ChatRoomMember.id.asc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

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
