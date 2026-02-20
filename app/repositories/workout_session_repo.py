# app/repositories/workout_session_repo.py
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import WorkoutSession, WorkoutSet
from app.repositories.base import BaseRepository


class WorkoutSessionRepository(BaseRepository[WorkoutSession]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=WorkoutSession, db=db)

    async def get_session_with_details(self, session_id: int, user_id: int) -> WorkoutSession | None:
        """獲取包含組數與動作名稱的完整訓練紀錄"""
        stmt = (
            select(self.model)
            .where(self.model.id == session_id, self.model.user_id == user_id)
            # 🔥 預先載入 sets，並且再往下一層載入 exercise，避免 N+1 查詢
            .options(selectinload(self.model.sets).joinedload(WorkoutSet.exercise))
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_user_sessions(self, user_id: int, page: int, size: int) -> dict[str, Any]:
        """查詢使用者的歷史訓練紀錄"""
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id)
            .options(selectinload(self.model.sets).joinedload(WorkoutSet.exercise))
            .order_by(desc(self.model.start_time))
        )
        return await self.get_with_pagination_query(stmt, page, size)

