import re
from typing import Any

from app.core.config import settings
from app.core.constants import ResourceType
from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import Note, User
from app.repositories.file_resource_repo import FileResourceRepository
from app.repositories.note_repo import NoteRepository
from app.schemas.note_schema import NoteCreate, NoteSearchParams, NoteUpdate


class NoteService:
    def __init__(self, note_repo: NoteRepository, file_resource_repo: FileResourceRepository) -> None:
        self.note_repo = note_repo
        self.file_resource_repo = file_resource_repo

    def _extract_image_urls(self, content: str) -> list[str]:
        """從文字中解析出本站上傳的圖片 URL"""
        if not content:
            return []
        pattern = rf"({settings.API_V1_STR}/files/public/[\w.-]+)"
        return list(set(re.findall(pattern, content)))

    async def create_note(self, user: User, obj_in: NoteCreate) -> Note:
        data = obj_in.model_dump()
        data["user_id"] = user.id
        note = await self.note_repo.create(data)

        urls = self._extract_image_urls(note.content)
        if urls:
            await self.file_resource_repo.bind_resources(
                user_id=user.id,
                urls=urls,
                resource_type=ResourceType.NOTE.value,
                resource_id=note.id,
            )

        return await self.get_note_by_id(note.id, user)

    async def get_note_by_id(self, note_id: int, user: User) -> Note:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權查看此筆記")
        return note

    async def search_notes(self, user: User, params: NoteSearchParams) -> dict[str, Any]:
        return await self.note_repo.search_notes(
            user_id=user.id,
            keyword=params.keyword,
            tag=params.tag,
            page=params.page,
            per_page=params.per_page,
        )

    async def update_note(self, note_id: int, user: User, obj_in: NoteUpdate) -> Note:
        old_note = await self.get_note_by_id(note_id, user)

        update_data = obj_in.model_dump(exclude_unset=True)
        # 先把舊內容快照存下來，避免 note_repo.update 造成 old_note 在同一 session 內被同步更新
        old_content = old_note.content if "content" in update_data else None
        updated_note = await self.note_repo.update(note_id, update_data)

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
                    user_id=user.id,
                    urls=list(added_urls),
                    resource_type=ResourceType.NOTE.value,
                    resource_id=updated_note.id,
                )

        return updated_note

    async def delete_note(self, note_id: int, user: User) -> bool:
        note = await self.get_note_by_id(note_id, user)

        urls = self._extract_image_urls(note.content or "")
        if urls:
            await self.file_resource_repo.unbind_resources(
                urls=urls,
                resource_type=ResourceType.NOTE.value,
                resource_id=note.id,
            )

        return await self.note_repo.delete(note.id)
