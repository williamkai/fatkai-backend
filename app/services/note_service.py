import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import ResourceType
from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.core.security import TokenUser
from app.repositories import FileResourceRepository, NoteRepository, UserRepository
from app.schemas.base import PageData
from app.schemas.note_schema import NoteCreate, NoteRead, NoteSearchParams, NoteUpdate


class NoteService:
    def __init__(
        self,
        session: AsyncSession,
        note_repo: NoteRepository,
        file_resource_repo: FileResourceRepository,
        user_repo: UserRepository,
    ) -> None:
        self.session = session
        self.note_repo = note_repo
        self.file_resource_repo = file_resource_repo
        self.user_repo = user_repo

    def _extract_image_urls(self, content: str) -> list[str]:
        """從文字中解析出本站上傳的圖片 URL"""
        if not content:
            return []
        pattern = rf"({settings.API_V1_STR}/files/public/[\w.-]+)"
        return list(set(re.findall(pattern, content)))

    async def create_note(self, user_id: int, obj_in: NoteCreate) -> NoteRead:
        data = obj_in.model_dump()
        data["user_id"] = user_id
        note = await self.note_repo.create(data)

        urls = self._extract_image_urls(note.content)
        if urls:
            await self.file_resource_repo.bind_resources(
                user_id=user_id,
                urls=urls,
                resource_type=ResourceType.NOTE.value,
                resource_id=note.id,
            )
        await self.session.commit()
        return NoteRead.model_validate(note)

    async def get_note_by_id(self, note_id: int, current_user: TokenUser) -> NoteRead:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權查看此筆記")
        return NoteRead.model_validate(note)

    async def search_notes(self, user_id: int, params: NoteSearchParams) -> PageData[NoteRead]:
        page_note_data = await self.note_repo.search_notes(
            user_id=user_id,
            keyword=params.keyword,
            tag=params.tag,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData[NoteRead](
            items=[NoteRead.model_validate(m) for m in page_note_data.items],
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
            raise AccessDeniedError(message="無權查看此筆記")

        update_data = obj_in.model_dump(exclude_unset=True)
        old_content = old_note.content if "content" in update_data else None
        updated_note = await self.note_repo.update(note_id, update_data)
        if not updated_note:
            raise NotFoundError(message="更新失敗，該筆記可能已被刪除")

        if "content" in update_data:
            old_urls = set(self._extract_image_urls(old_content or ""))
            new_urls = set(self._extract_image_urls(updated_note.content or ""))

            removed_urls = old_urls - new_urls
            if removed_urls:
                await self.file_resource_repo.unbind_resources(
                    urls=list(removed_urls),
                    resource_type=ResourceType.NOTE.value,
                    resource_id=updated_note.id,
                )

            added_urls = new_urls - old_urls
            if added_urls:
                await self.file_resource_repo.bind_resources(
                    user_id=current_user.user_id,
                    urls=list(added_urls),
                    resource_type=ResourceType.NOTE.value,
                    resource_id=updated_note.id,
                )

        await self.session.commit()
        return NoteRead.model_validate(updated_note)

    async def delete_note(self, note_id: int, current_user: TokenUser) -> bool:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權查看此筆記")

        urls = self._extract_image_urls(note.content or "")
        if urls:
            await self.file_resource_repo.unbind_resources(
                urls=urls,
                resource_type=ResourceType.NOTE.value,
                resource_id=note.id,
            )

        await self.note_repo.delete(note.id)
        await self.session.commit()
        return True
