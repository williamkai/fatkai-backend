from typing import Any

from sqlalchemy import SQLColumnExpression, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from sqlalchemy.sql.elements import ColumnElement

from app.features.date_invite.models import DateInvite, DateInviteLocation, DateLocation
from app.shared.base_repository import BaseRepository
from app.shared.constants import DateInviteStatus
from app.shared.types import LoaderOptions, PaginationResult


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

    async def list_open_invites_using_location(self, host_user_id: int, location_id: int) -> list[tuple[int, str]]:
        """一次查出同一 Host 尚未刪除、仍為 open 的引用任務。"""
        conditions = [
            DateInvite.host_user_id == host_user_id,
            DateInvite.status == DateInviteStatus.OPEN.value,
            DateInvite.deleted_at.is_(None),
            DateInviteLocation.location_id == location_id,
        ]
        stmt = (
            select(DateInvite.id, DateInvite.title)
            .join(DateInviteLocation, DateInviteLocation.invite_id == DateInvite.id)
            .where(*conditions)
            .order_by(DateInvite.id)
        )
        result = await self.db.execute(stmt)
        return [(row.id, row.title) for row in result]

    async def get_finalized_location_for_update(self, host_user_id: int, invite_id: int) -> DateInviteLocation | None:
        """鎖定 Host 的定案任務，與定案／刪除流程使用同一把父列鎖。"""
        conditions = [
            DateInvite.id == invite_id,
            DateInvite.host_user_id == host_user_id,
            DateInvite.deleted_at.is_(None),
            DateInvite.status == DateInviteStatus.FINALIZED.value,
            DateInviteLocation.is_finalized.is_(True),
        ]
        stmt = (
            select(DateInviteLocation)
            .join(DateInvite, DateInvite.id == DateInviteLocation.invite_id)
            .where(*conditions)
            .options(*self._finalized_location_opts())
            .with_for_update(of=DateInvite)
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def update_finalized_snapshot(self, link: DateInviteLocation, snapshot: dict[str, Any]) -> None:
        """只替換快照，不修改地點庫；由 Service 提交交易。"""
        link.location_snapshot = snapshot
        await self._save_to_db()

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

    @staticmethod
    def _finalized_location_opts() -> LoaderOptions:
        return (joinedload(DateInviteLocation.location),)
