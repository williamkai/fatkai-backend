from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.date_invite.models import DateInvite, DateInviteGuest, DateInviteLocation
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class DateInviteRepository(BaseRepository[DateInvite]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DateInvite, db=db)

    async def paginate_by_host(
        self, host_user_id: int, page: int = 1, per_page: int = 20
    ) -> PaginationResult[DateInvite]:
        """分頁列出 host 自己的約會邀請任務（列表用，不預載 locations/guests）。"""
        stmt = (
            select(DateInvite)
            .where(DateInvite.host_user_id == host_user_id, DateInvite.deleted_at.is_(None))
            .order_by(DateInvite.created_at.desc(), DateInvite.id.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_by_host_and_id(self, host_user_id: int, invite_id: int) -> DateInvite | None:
        """取得 host 自己的任務詳情（IDOR 防護），預載 locations 與其 location、guests。"""
        stmt = (
            select(DateInvite)
            .where(
                DateInvite.id == invite_id,
                DateInvite.host_user_id == host_user_id,
                DateInvite.deleted_at.is_(None),
            )
            .options(*self._detail_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_host_and_id_for_update(self, host_user_id: int, invite_id: int) -> DateInvite | None:
        """取得 host 自己的任務並鎖列，供定案與刪除流程使用。"""
        stmt = (
            select(DateInvite)
            .where(
                DateInvite.id == invite_id,
                DateInvite.host_user_id == host_user_id,
                DateInvite.deleted_at.is_(None),
            )
            .options(*self._detail_opts())
            .with_for_update(of=DateInvite)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    @staticmethod
    def _detail_opts() -> LoaderOptions:
        return (
            # to-many 用 selectinload，避免兩個集合以笛卡兒積展開列數；to-one 維持 joinedload
            selectinload(DateInvite.locations).joinedload(DateInviteLocation.location),
            selectinload(DateInvite.guests).joinedload(DateInviteGuest.response),
        )
