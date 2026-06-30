import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.file.services import FileService
from app.features.note.models import Note
from app.features.note.repositories import NoteRepository
from app.features.note.schemas.note_schema import (
    NoteCreate,
    NoteListRead,
    NotePublicFileRead,
    NotePublicListRead,
    NotePublicRead,
    NotePublicSearchParams,
    NoteRead,
    NoteSearchParams,
    NoteUpdate,
)
from app.shared.base_schema import PageData
from app.shared.constants import NoteVisibility, ResourceType
from app.shared.security import TokenUser

_WRITABLE_VISIBILITY = frozenset(
    {
        NoteVisibility.PRIVATE.value,
        NoteVisibility.PUBLIC.value,
    }
)
_CONTENT_PREVIEW_MAX_LEN = 80


class NoteService:
    def __init__(
        self,
        session: AsyncSession,
        note_repo: NoteRepository,
        file_service: FileService,
    ) -> None:
        self.session = session
        self.note_repo = note_repo
        self.file_service = file_service

    async def create_note(self, user_id: int, obj_in: NoteCreate) -> NoteRead:
        data = obj_in.model_dump()
        self._validate_writable_visibility(data["visibility"])
        data["user_id"] = user_id
        note = await self.note_repo.create(data)

        urls = self._extract_image_urls(note.content)
        if urls:
            await self.file_service.bind_resources(
                user_id=user_id,
                urls=urls,
                resource_type=ResourceType.NOTE.value,
                resource_id=note.id,
            )
        await self.session.commit()
        fresh = await self.note_repo.get_by_id(note.id)
        if not fresh:
            raise NotFoundError(message="找不到該筆記")
        return NoteRead.model_validate(fresh)

    async def get_note_by_id(self, note_id: int, current_user: TokenUser) -> NoteRead:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權查看此筆記")
        return NoteRead.model_validate(note)

    async def search_notes(self, user_id: int, params: NoteSearchParams) -> PageData[NoteListRead]:
        page_note_data = await self.note_repo.search_notes(
            user_id=user_id,
            keyword=params.keyword,
            tag=params.tag,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData[NoteListRead](
            items=[self._to_list_read(m) for m in page_note_data.items],
            total=page_note_data.total,
            page=page_note_data.page,
            per_page=page_note_data.per_page,
            total_pages=page_note_data.total_pages,
        )

    async def update_note(self, note_id: int, current_user: TokenUser, obj_in: NoteUpdate) -> NoteRead:
        old_note = await self.note_repo.get_by_id(note_id)
        if not old_note:
            raise NotFoundError(message="找不到該筆記")
        if old_note.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權修改此筆記")

        update_data = obj_in.model_dump(exclude_unset=True)
        if "visibility" in update_data and update_data["visibility"] is not None:
            self._validate_writable_visibility(update_data["visibility"])
        old_content = old_note.content if "content" in update_data else None
        updated_note = await self.note_repo.update(note_id, update_data)
        if not updated_note:
            raise NotFoundError(message="更新失敗，該筆記可能已被刪除")

        if "content" in update_data:
            old_urls = set(self._extract_image_urls(old_content or ""))
            new_urls = set(self._extract_image_urls(updated_note.content or ""))

            removed_urls = old_urls - new_urls
            urls_to_delete = await self.file_service.purge_files_by_urls(list(removed_urls)) if removed_urls else []

            added_urls = new_urls - old_urls
            if added_urls:
                await self.file_service.bind_resources(
                    user_id=current_user.user_id,
                    urls=list(added_urls),
                    resource_type=ResourceType.NOTE.value,
                    resource_id=updated_note.id,
                )
        else:
            urls_to_delete = []

        await self.session.commit()
        if urls_to_delete:
            await self.file_service.delete_from_disk(urls_to_delete)
        fresh = await self.note_repo.get_by_id(updated_note.id)
        if not fresh:
            raise NotFoundError(message="更新失敗，該筆記可能已被刪除")
        return NoteRead.model_validate(fresh)

    async def delete_note(self, note_id: int, current_user: TokenUser) -> bool:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權刪除此筆記")

        urls = self._extract_image_urls(note.content or "")
        urls_to_delete = await self.file_service.purge_files_by_urls(urls) if urls else []

        await self.note_repo.delete(note.id)
        await self.session.commit()
        if urls_to_delete:
            await self.file_service.delete_from_disk(urls_to_delete)
        return True

    async def list_public_notes(self, params: NotePublicSearchParams) -> PageData[NotePublicListRead]:
        page_data = await self.note_repo.list_public_notes(
            keyword=params.keyword,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData[NotePublicListRead](
            items=[self._to_public_list_read(m) for m in page_data.items],
            total=page_data.total,
            page=page_data.page,
            per_page=page_data.per_page,
            total_pages=page_data.total_pages,
        )

    async def get_public_note_by_id(self, note_id: int) -> NotePublicRead:
        note = await self.note_repo.get_public_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        return self._to_public_read(note)

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _validate_writable_visibility(value: str) -> None:
        if value not in _WRITABLE_VISIBILITY:
            raise BusinessError(message="visibility 僅支援 private 或 public")

    @staticmethod
    def _author_nickname(note: Note) -> str | None:
        """公開 API 僅回傳 profile 暱稱；未設定則 None（不暴露 username）。"""
        user = getattr(note, "user", None)
        if user is None:
            return None
        return user.nickname

    @classmethod
    def _to_public_read(cls, note: Note) -> NotePublicRead:
        base = NoteRead.model_validate(note)
        return NotePublicRead(
            id=base.id,
            title=base.title,
            content=base.content,
            tags=base.tags,
            author_nickname=cls._author_nickname(note),
            created_at=base.created_at,
            updated_at=base.updated_at,
            images=[NotePublicFileRead(url=img.url, file_type=img.file_type) for img in base.images],
        )

    @classmethod
    def _to_list_read(cls, note: Note) -> NoteListRead:
        content = note.content or ""
        return NoteListRead(
            id=note.id,
            title=note.title,
            tags=note.tags,
            visibility=note.visibility,
            content_preview=cls._build_content_preview(content),
            cover_image_url=cls._extract_cover_image_url(content),
            created_at=note.created_at,
            updated_at=note.updated_at,
        )

    @classmethod
    def _to_public_list_read(cls, note: Note) -> NotePublicListRead:
        base = cls._to_list_read(note)
        return NotePublicListRead(
            id=base.id,
            title=base.title,
            tags=base.tags,
            visibility=base.visibility,
            content_preview=base.content_preview,
            cover_image_url=base.cover_image_url,
            author_nickname=cls._author_nickname(note),
            created_at=base.created_at,
            updated_at=base.updated_at,
        )

    @staticmethod
    def _build_content_preview(content: str) -> str:
        """從 Markdown 內文提取純文字摘要。"""
        if not content:
            return ""
        text = re.sub(r"!\[.*?\]\(.*?\)", "", content)
        text = re.sub(r"\[.*?\]\(.*?\)", "", text)
        text = re.sub(r"[#*`>_\-]", "", text)
        return text.strip()[:_CONTENT_PREVIEW_MAX_LEN]

    @staticmethod
    def _extract_cover_image_url(content: str) -> str | None:
        """解析內文第一張 Markdown 圖片 URL。"""
        if not content:
            return None
        match = re.search(r"!\[.*?\]\((.*?)\)", content)
        return match.group(1) if match else None

    def _extract_image_urls(self, content: str) -> list[str]:
        """從文字中解析出本站上傳的圖片 URL"""
        if not content:
            return []
        pattern = rf"({settings.API_V1_STR}/files/public/[\w.-]+)"
        return list(set(re.findall(pattern, content)))
