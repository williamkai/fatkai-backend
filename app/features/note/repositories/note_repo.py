from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeVar

from sqlalchemy import Label, Select, cast, desc, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import CursorResult, RowMapping
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

from app.features.note.constants import NOTE_LIST_CONTENT_SCAN_MAX_CHARS
from app.features.note.models import Note
from app.shared.base_repository import BaseRepository
from app.shared.constants import NoteVisibility
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult

ProjectionType = TypeVar("ProjectionType")

# UTF-8 每字元最多 4 bytes;Alpine/musl 版 PostgreSQL 的 left()/substring() 文字層裁切
# 對複合 Unicode 序列(如 ZWJ 組合表情符號)計算字元邊界有缺陷,會切出無效位元組序列並拋
# CharacterNotInRepertoireError。改在 bytea 層級以位元組裁切(不受此缺陷影響),
# 保留足夠緩衝後於 Python 端安全解碼並精確裁切至字元數上限。
_CONTENT_EXCERPT_BYTE_BUDGET = NOTE_LIST_CONTENT_SCAN_MAX_CHARS * 4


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
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_update(self, record_id: int) -> Note | None:
        """鎖定並讀取未刪除的筆記（只鎖 Note 本身，images 以另一道 SELECT 載入）。

        更新 visibility 前必須鎖列，才能與 Admin 的條件式狀態轉移序列化，
        避免作者以過期的 visibility 判斷繞過重新審核。
        """
        stmt = (
            select(self.model)
            .where(self.model.id == record_id)
            .options(*self._private_read_opts())
            .with_for_update(of=self.model)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(self._filter_not_deleted(stmt))
        return result.scalars().first()

    async def search_notes(  # noqa: PLR0913
        self,
        user_id: int,
        keyword: str | None = None,
        tag: str | None = None,
        visibility: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[PrivateNoteListProjection]:
        """搜尋個人筆記列表，只投影產生摘要所需的有界內容。"""
        stmt = select(
            Note.id,
            Note.title,
            Note.tags,
            Note.visibility,
            self._content_excerpt(),
            Note.created_at,
            Note.updated_at,
        ).where(Note.user_id == user_id)

        if visibility:
            stmt = stmt.where(Note.visibility == visibility)

        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                or_(
                    Note.title.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    Note.content.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )

        if tag:
            stmt = stmt.where(Note.tags.op("@>")(cast([tag], JSONB)))

        stmt = stmt.order_by(
            desc(Note.updated_at),
            desc(Note.id),
        )
        stmt = self._filter_not_deleted(stmt)

        return await self._paginate_projection(
            stmt,
            mapper=self._to_private_list_projection,
            page=page,
            per_page=per_page,
        )

    async def list_public_notes(
        self,
        keyword: str | None = None,
        tag: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[PublicNoteListProjection]:
        """公開列表只投影有界content excerpt；暱稱由Use Case批次取得。"""
        stmt = self._list_projection_select().where(Note.visibility == NoteVisibility.PUBLIC.value)

        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                or_(
                    Note.title.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    Note.content.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )

        if tag:
            stmt = stmt.where(Note.tags.op("@>")(cast([tag], JSONB)))

        stmt = stmt.order_by(
            desc(Note.updated_at),
            desc(Note.id),
        )
        stmt = self._filter_not_deleted(stmt)

        return await self._paginate_projection(
            stmt,
            mapper=self._to_public_list_projection,
            page=page,
            per_page=per_page,
        )

    async def list_pending_notes(
        self,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[PublicNoteListProjection]:
        """Admin 審核佇列：全站 visibility=pending 筆記，依筆記建立時間由舊到新；駁回後重新申請不會更新 created_at。"""
        stmt = (
            self._list_projection_select()
            .where(Note.visibility == NoteVisibility.PENDING.value)
            .order_by(Note.created_at, Note.id)
        )
        stmt = self._filter_not_deleted(stmt)

        return await self._paginate_projection(
            stmt,
            mapper=self._to_public_list_projection,
            page=page,
            per_page=per_page,
        )

    async def get_public_by_id(self, note_id: int) -> Note | None:
        """取得單一公開筆記；非公開或不存在回傳 None。不載入 user。"""
        return await self._get_by_id_and_visibility(note_id, NoteVisibility.PUBLIC)

    async def list_public_by_tag_and_authors(self, tag: str, author_ids: list[int], limit: int) -> list[Note]:
        """取得指定作者的公開筆記（含全文與附件）；依建立時間由舊到新，供固定順序的導覽內容使用。"""
        if not author_ids:
            return []
        conditions = [
            self.model.visibility == NoteVisibility.PUBLIC.value,
            self.model.user_id.in_(author_ids),
            self.model.tags.op("@>")(cast([tag], JSONB)),
        ]
        stmt = (
            select(self.model)
            .options(*self._public_read_opts())
            .where(*conditions)
            .order_by(self.model.created_at, self.model.id)
            .limit(limit)
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_pending_by_id(self, note_id: int) -> Note | None:
        """取得單一待審筆記（含全文與附件）供 Admin 審核；非 pending 或不存在回傳 None。"""
        return await self._get_by_id_and_visibility(note_id, NoteVisibility.PENDING)

    async def transition_visibility(
        self, note_id: int, expected: NoteVisibility, target: NoteVisibility
    ) -> Note | None:
        """條件式狀態轉移：僅在目前 visibility 仍為 expected 時更新；已被他人改動則回傳 None。
        條件放進 UPDATE 的 WHERE，讓 PostgreSQL 在列鎖下重新評估，避免讀後寫的競態覆寫。"""
        conditions = [
            self.model.id == note_id,
            self.model.visibility == expected.value,
            self.model.deleted_at.is_(None),
        ]
        stmt = (
            update(self.model)
            .where(*conditions)
            .values(visibility=target.value)
            .execution_options(synchronize_session="fetch")
        )
        result: CursorResult = await self.db.execute(stmt)  # type: ignore[assignment]
        await self._save_to_db()
        if result.rowcount == 0:
            return None
        return await self.get_by_id(note_id)

    @staticmethod
    def _content_excerpt() -> Label[bytes]:
        """有界 content excerpt：只取前 N bytes，不載入完整內容。"""
        return func.substring(func.convert_to(Note.content, "UTF8"), 1, _CONTENT_EXCERPT_BYTE_BUDGET).label(
            "content_excerpt"
        )

    @staticmethod
    def _list_projection_select() -> Select[Any]:
        """公開列表與審核佇列共用的欄位投影：只取有界的 content excerpt，不載入完整內容（S-003）。"""
        return select(
            Note.id,
            Note.user_id,
            Note.title,
            Note.tags,
            Note.visibility,
            NoteRepository._content_excerpt(),
            Note.created_at,
            Note.updated_at,
        )

    async def _get_by_id_and_visibility(self, note_id: int, visibility: NoteVisibility) -> Note | None:
        stmt = (
            select(self.model)
            .options(*self._public_read_opts())
            .where(
                self.model.id == note_id,
                self.model.visibility == visibility.value,
            )
        )
        stmt = self._filter_not_deleted(stmt)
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
    def _private_read_opts() -> LoaderOptions:
        return (
            selectinload(Note.images),
            noload(Note.user),
        )

    @staticmethod
    def _public_read_opts() -> LoaderOptions:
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
            content_excerpt=NoteRepository._decode_content_excerpt(row["content_excerpt"]),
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
            content_excerpt=NoteRepository._decode_content_excerpt(row["content_excerpt"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _decode_content_excerpt(raw: bytes | None) -> str:
        """安全解碼有界 bytea 摘要;截斷處若落在多位元組字元中間,以 errors="ignore"
        捨棄該不完整的結尾位元組(至多 3 bytes),不影響其餘已完整字元。"""
        if not raw:
            return ""
        return raw.decode("utf-8", errors="ignore")[:NOTE_LIST_CONTENT_SCAN_MAX_CHARS]
