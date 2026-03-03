# app/services/note_service.py
import re
from typing import Any

from app.core.config import settings
from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import Note, User
from app.repositories.file_resource_repo import FileResourceRepository
from app.repositories.note_repo import NoteRepository
from app.schemas.note_schema import NoteCreate, NoteSearchParams, NoteUpdate


class NoteService:
    def __init__(self, note_repo: NoteRepository, file_repo: FileResourceRepository):
        self.note_repo = note_repo
        self.file_repo = file_repo

    def _extract_image_urls(self, content: str) -> list[str]:
        """
        [內部工具] 利用 Regex 從文字中解析出本站上傳的圖片 URL
        不論前端是用 Markdown `![](/v1/files/...)` 還是 HTML `<img src="/v1/files/...">` 都能抓到
        """
        if not content:
            return []
        # 動態組合我們的檔案路由前綴，例如: /v1/files/public/
        pattern = rf"({settings.API_V1_STR}/files/public/[\w.-]+)"
        # 使用 set 排除重複的網址
        return list(set(re.findall(pattern, content)))

    async def create_note(self, user: User, obj_in: NoteCreate) -> Note:
        # 1. 建立筆記
        data = obj_in.model_dump()
        data["user_id"] = user.id
        note = await self.note_repo.create(data)

        # 2. 自動綁定圖片
        urls = self._extract_image_urls(note.content)
        if urls:
            await self.file_repo.bind_resources(
                user_id=user.id,
                urls=urls,
                resource_type="note",
                resource_id=note.id
            )

        # 3. 重新撈取以獲得關聯的 images
        return await self.get_note_by_id(note.id, user)

    async def get_note_by_id(self, note_id: int, user: User) -> Note:
        note = await self.note_repo.get_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記")
        if note.user_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="無權查看此筆記")
        return note

    async def search_notes(self, user: User, params: NoteSearchParams) -> dict[str, Any]:
        return await self.note_repo.search_notes(
            user_id=user.id,
            keyword=params.keyword,
            page=params.page,
            per_page=params.per_page,
        )

    async def update_note(self, note_id: int, user: User, obj_in: NoteUpdate) -> Note:
        await self.get_note_by_id(note_id, user)

        update_data = obj_in.model_dump(exclude_unset=True)
        updated_note = await self.note_repo.update(note_id, update_data)

        # 若有更新內容，重新掃描並綁定圖片 (可能新增了圖片)
        if "content" in update_data:
            urls = self._extract_image_urls(updated_note.content)
            if urls:
                await self.file_repo.bind_resources(
                    user_id=user.id,
                    urls=urls,
                    resource_type="note",
                    resource_id=updated_note.id
                )

        return await self.get_note_by_id(note_id, user)

    async def delete_note(self, note_id: int, user: User) -> bool:
        note = await self.get_note_by_id(note_id, user)
        # 刪除 Note 時，資料庫的 cascade 設定會一併處理 (或把 FileResource 變成孤兒)
        return await self.note_repo.delete(note.id)
