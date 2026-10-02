from app.core.exceptions import NotFoundError
from app.features.note.models import Note
from app.features.note.repositories import NoteRepository
from app.features.note.repositories.note_repo import PublicNoteListProjection
from app.features.note.schemas.note_schema import NoteRead
from app.features.note.utils.content_preview import build_note_content_summary
from app.features.user.repositories import UserRepository
from app.shared.base_schema import PageData
from app.use_cases.note.constants import GUIDE_NOTES_MAX, GUIDE_TAG_PREFIX
from app.use_cases.note.schemas import (
    NoteAdminReviewDetailRead,
    NoteAdminReviewListRead,
    NoteAdminReviewParams,
    NoteGuideParams,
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
        """Admin 審核佇列：全站 visibility=pending 筆記，依筆記建立時間由舊到新（重新申請不更新排序）。"""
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

    async def get_pending_note_for_review(self, note_id: int) -> NoteAdminReviewDetailRead:
        """Admin 審核前讀取待審筆記全文與全部附件；只開放 pending，不讓 Admin 讀取他人私人筆記（L-050）。"""
        note = await self.note_repo.get_pending_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記，或該筆記目前非審核中狀態")
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id])
        base = NoteRead.model_validate(note)
        return NoteAdminReviewDetailRead(
            id=base.id,
            user_id=note.user_id,
            author_nickname=nicknames.get(note.user_id),
            title=base.title,
            content=base.content,
            tags=base.tags,
            created_at=base.created_at,
            updated_at=base.updated_at,
            images=base.images,
        )

    async def get_public_note_by_id(self, note_id: int) -> NotePublicRead:
        note = await self.note_repo.get_public_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id])
        return self._to_public_read(note, nicknames.get(note.user_id))

    async def list_guide_notes(self, params: NoteGuideParams) -> list[NotePublicRead]:
        """公開導覽文章：tag=guide:<類型> + 公開 + 作者為 admin；無資料回傳空清單（非 404）。"""
        admin_ids = await self.user_repo.list_admin_user_ids()
        notes = await self.note_repo.list_public_by_tag_and_authors(
            tag=f"{GUIDE_TAG_PREFIX}{params.type}",
            author_ids=admin_ids,
            limit=GUIDE_NOTES_MAX,
        )
        nicknames = await self.user_repo.map_nicknames_by_user_ids([note.user_id for note in notes])
        return [self._to_public_read(note, nicknames.get(note.user_id)) for note in notes]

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
