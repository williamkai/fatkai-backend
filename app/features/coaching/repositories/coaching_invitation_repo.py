from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.coaching.constants import InvitationStatus
from app.features.coaching.models import CoachingInvitation
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class CoachingInvitationRepository(BaseRepository[CoachingInvitation]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=CoachingInvitation, db=db)

    async def get_by_token_hash(self, token_hash: str, *, for_update: bool = False) -> CoachingInvitation | None:
        """依 token 雜湊查詢；for_update 鎖列並強制重讀，供接受邀請時序列化。"""
        stmt = select(self.model).where(self.model.token_hash == token_hash)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_owned(
        self,
        invitation_id: int,
        coach_user_id: int,
        *,
        for_update: bool = False,
    ) -> CoachingInvitation | None:
        """Owner-scope：只回傳該教練自己發出的邀請。"""
        stmt = select(self.model).where(self.model.id == invitation_id, self.model.coach_user_id == coach_user_id)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def count_pending(self, coach_user_id: int, now: datetime) -> int:
        """該教練目前待接受（未接受、未撤銷、未到期）的邀請數。"""
        stmt = (
            select(func.count())
            .select_from(self.model)
            .where(self.model.coach_user_id == coach_user_id, self._status_condition(InvitationStatus.PENDING, now))
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def paginate_by_coach(
        self,
        coach_user_id: int,
        *,
        status: InvitationStatus | None,
        now: datetime,
        page: int,
        per_page: int,
    ) -> PaginationResult[CoachingInvitation]:
        conditions: list[ColumnElement[bool]] = [self.model.coach_user_id == coach_user_id]
        if status is not None:
            conditions.append(self._status_condition(status, now))
        stmt = select(self.model).where(*conditions).order_by(self.model.created_at.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)

    def _status_condition(self, status: InvitationStatus, now: datetime) -> ColumnElement[bool]:
        """與 service 的狀態推導同序：已接受 → 已撤銷 → 已到期 → 待接受。"""
        open_pair = and_(self.model.accepted_at.is_(None), self.model.revoked_at.is_(None))
        match status:
            case InvitationStatus.ACCEPTED:
                return self.model.accepted_at.is_not(None)
            case InvitationStatus.REVOKED:
                return and_(self.model.accepted_at.is_(None), self.model.revoked_at.is_not(None))
            case InvitationStatus.EXPIRED:
                return and_(open_pair, self.model.expires_at <= now)
            case InvitationStatus.PENDING:
                return and_(open_pair, self.model.expires_at > now)
