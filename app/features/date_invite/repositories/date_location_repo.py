from sqlalchemy import SQLColumnExpression, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.features.date_invite.models import DateLocation
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class DateLocationRepository(BaseRepository[DateLocation]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateLocation, db=db)

    async def paginate_by_host(
        self, host_user_id: int, page: int = 1, per_page: int = 20
    ) -> PaginationResult[DateLocation]:
        """分頁列出 host 自己的地點庫。"""
        stmt = (
            select(DateLocation)
            .where(DateLocation.host_user_id == host_user_id, DateLocation.deleted_at.is_(None))
            .order_by(DateLocation.created_at.desc(), DateLocation.id.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_by_host_and_id(self, host_user_id: int, location_id: int) -> DateLocation | None:
        """取得 host 自己的地點（IDOR 防護）。"""
        stmt = select(DateLocation).where(
            DateLocation.id == location_id,
            DateLocation.host_user_id == host_user_id,
            DateLocation.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_ids_by_host_and_ids(self, host_user_id: int, location_ids: list[int]) -> set[int]:
        """批次確認哪些地點 id 屬於 host 且未刪除（IDOR 防護，一次查詢取代逐筆查）。"""
        if not location_ids:
            return set()
        stmt = select(DateLocation.id).where(
            DateLocation.id.in_(location_ids),
            DateLocation.host_user_id == host_user_id,
            DateLocation.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被地點圖片引用的 image_file_id 子集（批次 reference projection）。"""
        if not file_ids:
            return set()
        stmt = select(self.model.image_file_id).where(
            self.model.image_file_id.in_(file_ids),
            self.model.image_file_id.is_not(None),
            self.model.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return {row for row in result.scalars().all() if row is not None}

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """地點圖片是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(DateLocation.image_file_id == file_id_column, DateLocation.deleted_at.is_(None))
