# app/repositories/file_resource_repo.py
from typing import cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import UNBOUND_RESOURCE_ID
from app.models.file_resource import FileResource
from app.repositories.base import BaseRepository


class FileResourceRepository(BaseRepository[FileResource]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FileResource, db=db)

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
