from sqlalchemy import cast, desc, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from app.features.note.models import Note
from app.features.user.models import User
from app.shared.base_repository import BaseRepository
from app.shared.constants import NoteVisibility
from app.shared.types import PaginationResult


class NoteRepository(BaseRepository[Note]):
    """筆記資料存取。create() 回傳值不含預載關聯；寫入後序列化由 Service 以 get_by_id() re-fetch。"""

    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Note, db=db)

    async def get_by_id(self, record_id: int) -> Note | None:
        """覆寫：私人筆記讀取僅預載 images，不 JOIN user。"""
        stmt = select(self.model).where(self.model.id == record_id).options(*self._private_read_opts())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_user(self, note_id: int, user_id: int) -> Note | None:
        """取得使用者特定筆記（IDOR 防護）。"""
        stmt = (
            select(self.model)
            .where(self.model.id == note_id, self.model.user_id == user_id)
            .options(*self._private_read_opts())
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

        stmt = stmt.options(*self._list_opts()).order_by(desc(self.model.updated_at))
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
            .options(*self._public_list_opts())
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
            .options(*self._public_read_opts())
            .where(
                self.model.id == note_id,
                self.model.visibility == NoteVisibility.PUBLIC.value,
            )
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    def _note_author_opts() -> tuple:
        """公開筆記 nested User：僅 profile。"""
        return (
            noload(User.role),
            joinedload(User.profile),
            noload(User.module_access),
            noload(User.metric_logs),
            noload(User.social_accounts),
        )

    @staticmethod
    def _private_read_opts() -> tuple:
        return (
            selectinload(Note.images),
            noload(Note.user),
        )

    @staticmethod
    def _list_opts() -> tuple:
        return (
            noload(Note.user),
            noload(Note.images),
        )

    @staticmethod
    def _public_list_opts() -> tuple:
        return (
            joinedload(Note.user).options(*NoteRepository._note_author_opts()),
            noload(Note.images),
        )

    @staticmethod
    def _public_read_opts() -> tuple:
        return (
            joinedload(Note.user).options(*NoteRepository._note_author_opts()),
            selectinload(Note.images),
        )
