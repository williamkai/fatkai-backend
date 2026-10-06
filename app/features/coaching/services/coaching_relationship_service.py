from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.coaching.models import CoachingRelationship
from app.features.coaching.repositories import CoachingRelationshipRepository
from app.features.coaching.schemas.relationship_schema import RelationshipRead
from app.utils.date_utils import now_utc


class CoachingRelationshipService:
    """指導關係：解除，以及供 Use Case 組合的 uncommitted 建立入口。"""

    def __init__(self, session: AsyncSession, relationship_repo: CoachingRelationshipRepository) -> None:
        self.session = session
        self.relationship_repo = relationship_repo

    async def end(self, user_id: int, relationship_id: int) -> RelationshipRead:
        """任一當事人解除關係；鎖列後冪等，保留首次 ended_at 與解除者；不動任何人的訓練紀錄。"""
        relationship = await self.relationship_repo.get_for_participant(relationship_id, user_id, for_update=True)
        if relationship is None:
            raise NotFoundError(message="找不到指導關係")
        if relationship.ended_at is None:
            # 以 created_at 為下限，避免應用程式與資料庫時鐘些微偏差違反 ended_at >= created_at
            ended_at = max(now_utc(), relationship.created_at)
            await self.relationship_repo.update_instance(
                relationship, {"ended_at": ended_at, "ended_by_user_id": user_id}
            )
            await self.session.commit()
        return RelationshipRead.model_validate(relationship)

    async def _create_uncommitted(
        self,
        coach_user_id: int,
        trainee_user_id: int,
        consent_version: int,
    ) -> CoachingRelationship:
        """建立有效關係；同一有方向組合已有有效關係回 409。只 flush，commit 由 Use Case 負責。"""
        if await self.relationship_repo.get_active_pair(coach_user_id, trainee_user_id) is not None:
            raise ConflictError(message="你與這位教練已經綁定")
        data = {
            "coach_user_id": coach_user_id,
            "trainee_user_id": trainee_user_id,
            "consent_version": consent_version,
        }
        try:
            # savepoint：兩份邀請同時接受撞 partial unique index 時，只回滾這次建立
            async with self.session.begin_nested():
                return await self.relationship_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="你與這位教練已經綁定") from db_err
            raise
