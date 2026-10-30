from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from sqlalchemy import ColumnElement, delete, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError
from app.features.file.constants import FileBoundStatus
from app.features.file.models import FileResource
from app.shared.base_repository import BaseRepository
from app.shared.constants import FilePurpose
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import PaginationResult


@dataclass(frozen=True, slots=True)
class AdminFileFilters:
    """Admin 檔案列表的篩選條件；與分頁參數分開，避免單一查詢方法參數過長。

    `bound_exists` 由呼叫端提供，因為「被引用」跨到 note／food／exercise／date location／image transform job，
    不屬於本 repository 的查詢範圍。
    """

    bound_status: FileBoundStatus | str = FileBoundStatus.ALL
    bound_exists: Sequence[ColumnElement[bool]] = ()
    user_id: int | None = None
    keyword: str | None = None
    media_type: str | None = None


class FileResourceRepository(BaseRepository[FileResource]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FileResource, db=db)

    async def get_by_user_and_urls_for_update(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依ID升冪鎖定指定使用者與URL的一般附件 FileResource。
        素材庫資產（purpose=library）刻意排除：依 Library Asset 契約，系統不追蹤手動貼上的 URL 引用，
        否則 Admin 把素材貼進自己的 Note 後就會被記成附件而無法刪除。"""
        if not urls:
            return []
        conditions = [
            self.model.user_id == user_id,
            self.model.url.in_(urls),
            self.model.purpose == FilePurpose.ATTACHMENT.value,
        ]
        stmt = (
            select(self.model)
            .where(*conditions)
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

    async def list_existing_urls(self, urls: list[str]) -> set[str]:
        """回傳這批 URL 中仍有 FileResource 記錄的子集，供磁碟殘留檔掃描判斷是否已登記。"""
        if not urls:
            return set()
        stmt = select(self.model.url).where(self.model.url.in_(urls))
        return set((await self.db.execute(stmt)).scalars().all())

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
        filters: AdminFileFilters | None = None,
    ) -> PaginationResult[FileResource]:
        """Admin 檔案列表：分頁 + 綁定狀態、檔名關鍵字與媒體大類篩選。"""
        criteria = filters or AdminFileFilters()
        conditions: list[ColumnElement[bool]] = []
        if criteria.user_id is not None:
            conditions.append(self.model.user_id == criteria.user_id)
        if criteria.keyword:
            conditions.append(self.model.filename.ilike(f"%{escape_like(criteria.keyword)}%", escape=LIKE_ESCAPE_CHAR))
        if criteria.media_type:
            conditions.append(self.model.file_type.startswith(f"{criteria.media_type}/"))
        conditions.extend(self._bound_status_conditions(criteria.bound_status, criteria.bound_exists))

        stmt = select(self.model).where(*conditions).order_by(self.model.created_at.desc(), self.model.id.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_orphans(
        self,
        *,
        bound_exists: Sequence[ColumnElement[bool]],
        created_before: datetime,
        user_id: int | None = None,
    ) -> list[FileResource]:
        """取得嚴格早於cutoff且未被引用的FileResource；素材庫資產永不列入。"""
        conditions = [self.model.created_at < created_before, *self._orphan_conditions(bound_exists)]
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

    # ─────────────────────────────────────────────────────────────────────────────
    def _bound_status_conditions(
        self,
        bound_status: FileBoundStatus | str,
        bound_exists: Sequence[ColumnElement[bool]],
    ) -> list[ColumnElement[bool]]:
        """把列表的綁定狀態篩選翻成 where 條件；all 不加限制，未知值直接報錯而非靜默放行。"""
        try:
            status = FileBoundStatus(bound_status)
        except ValueError as e:
            raise BusinessError(message=f"不支援的綁定狀態篩選：{bound_status}") from e
        if status is FileBoundStatus.LIBRARY:
            return [self.model.purpose == FilePurpose.LIBRARY]
        if not bound_exists:
            return []
        if status is FileBoundStatus.ORPHAN:
            return self._orphan_conditions(bound_exists)
        if status is FileBoundStatus.BOUND:
            return [or_(*bound_exists)]
        return []

    def _orphan_conditions(self, bound_exists: Sequence[ColumnElement[bool]]) -> list[ColumnElement[bool]]:
        """孤兒 = 沒有任何 feature 引用，且不是素材庫永久資產。

        素材庫資產本來就不綁任何內容，若只看引用關係會被判成孤兒而遭批次清除。
        """
        return [*(~clause for clause in bound_exists), self.model.purpose != FilePurpose.LIBRARY]
