from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.coaching.constants import RelationshipRole, RelationshipState
from app.features.coaching.models import CoachingRelationship
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class CoachingRelationshipRepository(BaseRepository[CoachingRelationship]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=CoachingRelationship, db=db)

    async def get_active_pair(self, coach_user_id: int, trainee_user_id: int) -> CoachingRelationship | None:
        stmt = select(self.model).where(
            self.model.coach_user_id == coach_user_id,
            self.model.trainee_user_id == trainee_user_id,
            self.model.ended_at.is_(None),
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def get_active_for_coach(
        self,
        relationship_id: int,
        coach_user_id: int,
        *,
        for_update: bool = False,
    ) -> CoachingRelationship | None:
        """Owner-scope：只回傳請求者擔任教練、且尚未解除的關係；其餘情況一律視為不存在。

        for_update 鎖列並強制重讀：解除關係與課表寫入共用這把鎖，避免解除後仍寫入。
        """
        stmt = select(self.model).where(
            self.model.id == relationship_id,
            self.model.coach_user_id == coach_user_id,
            self.model.ended_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def list_active_as_trainee(self, trainee_user_id: int, *, limit: int) -> list[CoachingRelationship]:
        """學員目前所有有效關係（有上限，my-training 依此批次載入課表）。"""
        stmt = (
            select(self.model)
            .where(self.model.trainee_user_id == trainee_user_id, self.model.ended_at.is_(None))
            .order_by(self.model.created_at.asc(), self.model.id.asc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_for_participant(
        self,
        relationship_id: int,
        user_id: int,
        *,
        for_update: bool = False,
    ) -> CoachingRelationship | None:
        """Owner-scope：只有關係的當事人（教練或學員）取得得到。"""
        stmt = select(self.model).where(
            self.model.id == relationship_id,
            or_(self.model.coach_user_id == user_id, self.model.trainee_user_id == user_id),
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def paginate_by_participant(
        self,
        user_id: int,
        *,
        role: RelationshipRole | None,
        state: RelationshipState | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[CoachingRelationship]:
        """列出本人參與的關係；role 為 None 時兩個方向都列。"""
        conditions: list[ColumnElement[bool]] = [self._participant_condition(user_id, role)]
        if state is RelationshipState.ACTIVE:
            conditions.append(self.model.ended_at.is_(None))
        elif state is RelationshipState.ENDED:
            conditions.append(self.model.ended_at.is_not(None))
        stmt = select(self.model).where(*conditions).order_by(self.model.created_at.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)

    def _participant_condition(self, user_id: int, role: RelationshipRole | None) -> ColumnElement[bool]:
        if role is RelationshipRole.COACH:
            return self.model.coach_user_id == user_id
        if role is RelationshipRole.TRAINEE:
            return self.model.trainee_user_id == user_id
        return or_(self.model.coach_user_id == user_id, self.model.trainee_user_id == user_id)
