from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.models.workout_set import WorkoutSet
from app.shared.base_repository import BaseRepository
from app.utils.date_utils import now_utc


class WorkoutSetRepository(BaseRepository[WorkoutSet]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=WorkoutSet, db=db)

    async def delete_by_session_id(self, session_id: int) -> None:
        stmt = delete(self.model).where(self.model.session_id == session_id)
        await self.db.execute(stmt)
        await self._save_to_db()

    async def soft_delete_by_session_id(self, session_id: int) -> None:
        """Session 軟刪除時，將底下組數一併留下墓碑，供離線同步得知組數已消失。"""
        stmt = (
            update(self.model)
            .where(self.model.session_id == session_id)
            .values(deleted_at=now_utc())
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self._save_to_db()
