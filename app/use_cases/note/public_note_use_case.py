from app.core.exceptions import NotFoundError
from app.features.note.models import Note
from app.features.note.repositories import NoteRepository
from app.features.note.repositories.note_repo import PublicNoteListProjection
from app.features.note.schemas.note_schema import NoteRead
from app.features.note.utils.content_preview import build_note_content_summary
from app.features.user.repositories import UserRepository
from app.shared.base_schema import PageData
from app.use_cases.note.schemas import (
    NoteAdminReviewListRead,
    NoteAdminReviewParams,
    NotePublicFileRead,
    NotePublicListRead,
    NotePublicRead,
    NotePublicSearchParams,
)


class PublicNoteUseCase:
    """筆記跨 feature 讀取聚合：Note 與 User nickname projection（公開列表與 Admin 審核佇列共用）。"""

    def __init__(self, note_repo: NoteRepository, user_repo: UserRepository) -> None:
        self.note_repo = note_repo
        self.user_repo = user_repo

    async def list_public_notes(self, params: NotePublicSearchParams) -> PageData[NotePublicListRead]:
        page_data = await self.note_repo.list_public_notes(
            keyword=params.keyword,
            tag=params.tag,
            page=params.page,
            per_page=params.per_page,
        )
        records = list(page_data.items)
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id for note in records])
        return PageData.from_pagination(
            page_data,
            [self._to_public_list_read(note, nicknames.get(note.user_id)) for note in records],
        )

    async def list_pending_notes(self, params: NoteAdminReviewParams) -> PageData[NoteAdminReviewListRead]:
        """Admin 審核佇列：全站 visibility=pending 筆記，先進先出。"""
        page_data = await self.note_repo.list_pending_notes(page=params.page, per_page=params.per_page)
        records = list(page_data.items)
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id for note in records])
        return PageData.from_pagination(
            page_data,
            [self._to_admin_review_list_read(note, nicknames.get(note.user_id)) for note in records],
        )

    async def list_public_notes_for_admin(self, params: NotePublicSearchParams) -> PageData[NoteAdminReviewListRead]:
        """Admin 瀏覽全站公開筆記（供下架用）：查詢與 list_public_notes 相同，回傳形狀含 user_id。"""
        page_data = await self.note_repo.list_public_notes(
            keyword=params.keyword,
            tag=params.tag,
            page=params.page,
            per_page=params.per_page,
        )
        records = list(page_data.items)
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id for note in records])
        return PageData.from_pagination(
            page_data,
            [self._to_admin_review_list_read(note, nicknames.get(note.user_id)) for note in records],
        )

    async def get_public_note_by_id(self, note_id: int) -> NotePublicRead:
        note = await self.note_repo.get_public_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id])
        return self._to_public_read(note, nicknames.get(note.user_id))

    @staticmethod
    def _to_public_read(note: Note, author_nickname: str | None) -> NotePublicRead:
        base = NoteRead.model_validate(note)
        return NotePublicRead(
            id=base.id,
            title=base.title,
            content=base.content,
            tags=base.tags,
            author_nickname=author_nickname,
            created_at=base.created_at,
            updated_at=base.updated_at,
            images=[NotePublicFileRead(url=img.url, file_type=img.file_type) for img in base.images],
        )

    @staticmethod
    def _to_public_list_read(note: PublicNoteListProjection, author_nickname: str | None) -> NotePublicListRead:
        summary = build_note_content_summary(note.content_excerpt)
        return NotePublicListRead(
            id=note.id,
            title=note.title,
            tags=note.tags,
            visibility=note.visibility,
            content_preview=summary.content_preview,
            cover_image_url=summary.cover_image_url,
            author_nickname=author_nickname,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )

    @staticmethod
    def _to_admin_review_list_read(
        note: PublicNoteListProjection, author_nickname: str | None
    ) -> NoteAdminReviewListRead:
        summary = build_note_content_summary(note.content_excerpt)
        return NoteAdminReviewListRead(
            id=note.id,
            user_id=note.user_id,
            title=note.title,
            tags=note.tags,
            content_preview=summary.content_preview,
            cover_image_url=summary.cover_image_url,
            author_nickname=author_nickname,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )
