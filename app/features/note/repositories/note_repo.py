# app/repositories/note_repo.py

from sqlalchemy import cast, desc, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.features.note.models import Note
from app.features.user.models import User
from app.shared.base_repository import BaseRepository
from app.shared.constants import NoteVisibility
from app.shared.types import PaginationResult


class NoteRepository(BaseRepository[Note]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Note, db=db)

    async def search_notes(
        self,
        user_id: int,
        keyword: str | None = None,
        tag: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[Note]:
        """搜尋個人的筆記列表"""
        stmt = select(self.model).where(self.model.user_id == user_id)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.title.ilike(pattern),
                    self.model.content.ilike(pattern),
                )
            )

        if tag:
            stmt = stmt.where(self.model.tags.op("@>")(cast([tag], JSONB)))

        stmt = stmt.order_by(desc(self.model.updated_at))
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def list_public_notes(
        self,
        keyword: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[Note]:
        """公開筆記列表（僅 visibility=public）"""
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.user).joinedload(User.profile),
                selectinload(self.model.images),
            )
            .where(self.model.visibility == NoteVisibility.PUBLIC.value)
        )

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.title.ilike(pattern),
                    self.model.content.ilike(pattern),
                )
            )

        stmt = stmt.order_by(desc(self.model.updated_at))
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_public_by_id(self, note_id: int) -> Note | None:
        """取得單一公開筆記；非公開或不存在回傳 None"""
        stmt = (
            select(self.model)
            .options(
                joinedload(self.model.user).joinedload(User.profile),
                selectinload(self.model.images),
            )
            .where(
                self.model.id == note_id,
                self.model.visibility == NoteVisibility.PUBLIC.value,
            )
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()
