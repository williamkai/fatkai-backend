# app/repositories/note_repo.py
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.note import Note
from app.repositories.base import BaseRepository


class NoteRepository(BaseRepository[Note]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=Note, db=db)

    async def search_notes(
        self,
        user_id: int,
        keyword: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict[str, Any]:
        """搜尋個人的筆記列表"""
        stmt = select(self.model).where(self.model.user_id == user_id)

        if keyword:
            pattern = f"%{keyword}%"
            # 同時搜尋標題與內容
            stmt = stmt.where(
                or_(
                    self.model.title.ilike(pattern),
                    self.model.content.ilike(pattern),
                    self.model.tags.ilike(pattern),
                )
            )

        # 依更新時間由新到舊排序
        stmt = stmt.order_by(desc(self.model.updated_at))
        return await self.get_with_pagination_query(stmt, page, per_page)
