from typing import cast

from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.file.models import FileResource
from app.shared.base_repository import BaseRepository
from app.shared.constants import UNBOUND_RESOURCE_ID


class FileResourceRepository(BaseRepository[FileResource]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FileResource, db=db)

    async def get_by_urls(self, urls: list[str]) -> list[FileResource]:
        """依 URL 清單查詢檔案記錄。"""
        if not urls:
            return []
        result = await self.db.execute(select(self.model).where(self.model.url.in_(urls)))
        return list(result.scalars().all())

    async def get_by_user_and_urls(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依 URL 清單查詢指定使用者上傳的檔案記錄。"""
        if not urls:
            return []
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.url.in_(urls))
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_all(self, user_id: int | None = None) -> list[FileResource]:
        """取得檔案記錄。user_id=None 時回傳全部（admin 用），否則只回傳該使用者的。"""
        stmt = select(self.model).order_by(self.model.created_at.desc())
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_orphans(self, user_id: int | None = None) -> list[FileResource]:
        """取得孤兒（未綁定）檔案記錄。user_id=None 時回傳全部（admin 用）。"""
        stmt = (
            select(self.model)
            .where(self.model.resource_id == UNBOUND_RESOURCE_ID)
            .order_by(self.model.created_at.desc())
        )
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id_and_user(self, file_id: int, user_id: int | None = None) -> FileResource | None:
        """依 ID 查詢；user_id=None 時不限所有權（admin 用）。"""
        stmt = select(self.model).where(self.model.id == file_id)
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def delete_by_ids(self, ids: list[int]) -> int:
        """依 ID 清單刪除檔案記錄，回傳刪除筆數。"""
        if not ids:
            return 0
        result = await self.db.execute(delete(self.model).where(self.model.id.in_(ids)))
        return cast(CursorResult, result).rowcount

    async def bind_resources(self, user_id: int, urls: list[str], resource_type: str, resource_id: int) -> int:
        """
        將「暫存狀態 (resource_id=0)」的圖片，正式綁定到建立好的筆記/文章上
        """
        if not urls:
            return 0

        stmt = (
            update(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.url.in_(urls),
                self.model.resource_id == UNBOUND_RESOURCE_ID,
            )
            .values(resource_type=resource_type, resource_id=resource_id)
        )
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return cast(CursorResult, result).rowcount

    async def unbind_resources(self, urls: list[str], resource_type: str, resource_id: int) -> int:
        """
        將指定 URLs 的圖片從資源解綁，恢復為暫存狀態 (resource_id=UNBOUND_RESOURCE_ID)
        resource_type 保留不清除，與 bind_resources 以 resource_id 判斷綁定狀態一致。
        """
        if not urls:
            return 0

        stmt = (
            update(self.model)
            .where(
                self.model.url.in_(urls),
                self.model.resource_type == resource_type,
                self.model.resource_id == resource_id,
            )
            .values(resource_id=UNBOUND_RESOURCE_ID)  # 只重置 resource_id
        )
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return cast(CursorResult, result).rowcount
