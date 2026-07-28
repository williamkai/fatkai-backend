from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

from sqlalchemy import Select, cast, desc, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

from app.features.note.constants import NOTE_LIST_CONTENT_SCAN_MAX_CHARS
from app.features.note.models import Note
from app.shared.base_repository import BaseRepository
from app.shared.constants import NoteVisibility
from app.shared.types import PaginationResult

ProjectionType = TypeVar("ProjectionType")


@dataclass(frozen=True, slots=True)
class PrivateNoteListProjection:
    id: int
    title: str
    tags: list[str] | None
    visibility: str
    content_excerpt: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PublicNoteListProjection:
    id: int
    user_id: int
    title: str
    tags: list[str] | None
    visibility: str
    content_excerpt: str
    created_at: datetime
    updated_at: datetime


class NoteRepository(BaseRepository[Note]):
    """筆記資料存取。create()不含預載關聯；Service在commit前以get_by_id()載入回應graph。"""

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
            .where(
                self.model.id == note_id,
                self.model.user_id == user_id,
            )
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
    ) -> PaginationResult[PrivateNoteListProjection]:
        """搜尋個人筆記列表，只投影產生摘要所需的有界內容。"""
        stmt = select(
            Note.id,
            Note.title,
            Note.tags,
            Note.visibility,
            func.left(
                Note.content,
                NOTE_LIST_CONTENT_SCAN_MAX_CHARS,
            ).label("content_excerpt"),
            Note.created_at,
            Note.updated_at,
        ).where(Note.user_id == user_id)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    Note.title.ilike(pattern),
                    Note.content.ilike(pattern),
                )
            )

        if tag:
            stmt = stmt.where(Note.tags.op("@>")(cast([tag], JSONB)))

        stmt = stmt.order_by(
            desc(Note.updated_at),
            desc(Note.id),
        )

        return await self._paginate_projection(
            stmt,
            mapper=self._to_private_list_projection,
            page=page,
            per_page=per_page,
        )

    async def list_public_notes(
        self,
        keyword: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[PublicNoteListProjection]:
        """公開列表只投影有界content excerpt；暱稱由Use Case批次取得。"""
        stmt = select(
            Note.id,
            Note.user_id,
            Note.title,
            Note.tags,
            Note.visibility,
            func.left(
                Note.content,
                NOTE_LIST_CONTENT_SCAN_MAX_CHARS,
            ).label("content_excerpt"),
            Note.created_at,
            Note.updated_at,
        ).where(Note.visibility == NoteVisibility.PUBLIC.value)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    Note.title.ilike(pattern),
                    Note.content.ilike(pattern),
                )
            )

        stmt = stmt.order_by(
            desc(Note.updated_at),
            desc(Note.id),
        )

        return await self._paginate_projection(
            stmt,
            mapper=self._to_public_list_projection,
            page=page,
            per_page=per_page,
        )

    async def get_public_by_id(self, note_id: int) -> Note | None:
        """取得單一公開筆記；非公開或不存在回傳 None。不載入 user。"""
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

    async def _paginate_projection(
        self,
        stmt: Select,
        mapper: Callable[[RowMapping], ProjectionType],
        *,
        page: int,
        per_page: int,
    ) -> PaginationResult[ProjectionType]:
        """分頁執行欄位投影查詢，並將RowMapping轉換為指定projection。"""
        raw = await self.get_with_pagination_query(
            stmt,
            page=page,
            per_page=per_page,
            as_mapping=True,
        )

        return PaginationResult[ProjectionType](
            items=[mapper(row) for row in raw["items"]],
            total=raw["total"],
            page=raw["page"],
            per_page=raw["per_page"],
            total_pages=raw["total_pages"],
        )

    @staticmethod
    def _private_read_opts() -> tuple:
        return (
            selectinload(Note.images),
            noload(Note.user),
        )

    @staticmethod
    def _public_read_opts() -> tuple:
        return (
            noload(Note.user),
            selectinload(Note.images),
        )

    @staticmethod
    def _to_private_list_projection(
        row: RowMapping,
    ) -> PrivateNoteListProjection:
        return PrivateNoteListProjection(
            id=row["id"],
            title=row["title"],
            tags=row["tags"],
            visibility=row["visibility"],
            content_excerpt=row["content_excerpt"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _to_public_list_projection(
        row: RowMapping,
    ) -> PublicNoteListProjection:
        return PublicNoteListProjection(
            id=row["id"],
            user_id=row["user_id"],
            title=row["title"],
            tags=row["tags"],
            visibility=row["visibility"],
            content_excerpt=row["content_excerpt"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
