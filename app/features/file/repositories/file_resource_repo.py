from collections.abc import Sequence
from datetime import datetime
from typing import cast

from sqlalchemy import ColumnElement, delete, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.file.models import FileResource
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class FileResourceRepository(BaseRepository[FileResource]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FileResource, db=db)

    async def get_by_user_and_urls_for_update(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依ID升冪鎖定指定使用者與URL的FileResource。"""
        if not urls:
            return []
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id, self.model.url.in_(urls))
            .order_by(self.model.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_ids_for_update(self, file_ids: list[int]) -> list[FileResource]:
        """依ID升冪鎖定仍存在的FileResource。"""
        if not file_ids:
            return []
        stmt = (
            select(self.model)
            .where(self.model.id.in_(file_ids))
            .order_by(self.model.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id_for_update(self, file_id: int) -> FileResource | None:
        """鎖定FileResource並強制重讀最新scalar state。"""
        stmt = (
            select(self.model)
            .where(self.model.id == file_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def paginate_admin_files(
        self,
        *,
        page: int,
        per_page: int,
        bound_status: str = "all",
        bound_exists: Sequence[ColumnElement[bool]] = (),
        user_id: int | None = None,
    ) -> PaginationResult[FileResource]:
        """Admin 檔案列表：分頁 + 由呼叫端提供的綁定 EXISTS 條件篩選。"""
        stmt = select(self.model).order_by(self.model.created_at.desc(), self.model.id.desc())
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        if bound_status == "orphan" and bound_exists:
            stmt = stmt.where(*(~clause for clause in bound_exists))
        elif bound_status == "bound" and bound_exists:
            stmt = stmt.where(or_(*bound_exists))
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_orphans(
        self,
        *,
        bound_exists: Sequence[ColumnElement[bool]],
        created_before: datetime,
        user_id: int | None = None,
    ) -> list[FileResource]:
        """取得嚴格早於cutoff且未被引用的FileResource。"""
        conditions = [self.model.created_at < created_before, *(~clause for clause in bound_exists)]
        if user_id is not None:
            conditions.append(self.model.user_id == user_id)
        stmt = select(self.model).where(*conditions).order_by(self.model.created_at.desc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def delete_by_ids(self, ids: list[int]) -> int:
        """依 ID 清單刪除檔案記錄，回傳刪除筆數。"""
        if not ids:
            return 0
        result = await self.db.execute(delete(self.model).where(self.model.id.in_(ids)))
        return cast(CursorResult, result).rowcount
