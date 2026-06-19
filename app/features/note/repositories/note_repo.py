from sqlalchemy import cast, desc, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from app.features.note.models import Note
from app.features.user.models import User
from app.shared.base_repository import BaseRepository
from app.shared.constants import NoteVisibility
from app.shared.types import PaginationResult


def _private_note_read_options() -> tuple:
    return (
        selectinload(Note.images),
        noload(Note.user),
    )


class NoteRepository(BaseRepository[Note]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Note, db=db)

    async def get_by_id(self, record_id: int) -> Note | None:
        """覆寫：私人筆記讀取僅預載 images，不 JOIN user。"""
        stmt = select(self.model).where(self.model.id == record_id).options(*_private_note_read_options())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_user(self, note_id: int, user_id: int) -> Note | None:
        """取得使用者特定筆記（IDOR 防護）。"""
        stmt = (
            select(self.model)
            .where(self.model.id == note_id, self.model.user_id == user_id)
            .options(*_private_note_read_options())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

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

        stmt = stmt.options(*_private_note_read_options()).order_by(desc(self.model.updated_at))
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
