from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.models.workout_set import WorkoutSet
from app.shared.base_repository import BaseRepository


class WorkoutSetRepository(BaseRepository[WorkoutSet]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=WorkoutSet, db=db)

    async def delete_by_session_id(self, session_id: int) -> None:
        stmt = delete(self.model).where(self.model.session_id == session_id)
        await self.db.execute(stmt)
        await self._save_to_db()
