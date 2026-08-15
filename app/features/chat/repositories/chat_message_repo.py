from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.models import ChatMessage
from app.shared.base_repository import BaseRepository


class ChatMessageRepository(BaseRepository[ChatMessage]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ChatMessage, db=db)

    async def list_before(self, room_id: int, before_id: int | None, limit: int) -> Sequence[ChatMessage]:
        """Cursor 分頁：取得 room_id 底下 id < before_id 的最新 limit 筆，依 id 由新到舊排序；
        before_id 為 None 代表首次載入，取最新 limit 筆。故意不過濾軟刪除，理由同 Comment：
        已刪除訊息仍保留在原本的串位置，Service 層再將 content 隱藏。"""
        conditions = [ChatMessage.room_id == room_id]
        if before_id is not None:
            conditions.append(ChatMessage.id < before_id)
        stmt = select(ChatMessage).where(*conditions).order_by(ChatMessage.id.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()
