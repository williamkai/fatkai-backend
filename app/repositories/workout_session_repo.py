# app/repositories/workout_session_repo.py
from datetime import date

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import ColumnElement

from app.core.types import PaginationResult
from app.models import WorkoutSession, WorkoutSet
from app.repositories.base import BaseRepository
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date


class WorkoutSessionRepository(BaseRepository[WorkoutSession]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=WorkoutSession, db=db)

    def _start_tpe_calendar_date(self) -> ColumnElement:
        """訓練開始時間在台北時區的曆日（與列表 start_date/end_date 語意一致）。"""
        return timestamptz_to_tpe_calendar_date(self.model.start_time)

    async def get_session_with_details(self, session_id: int, user_id: int) -> WorkoutSession | None:
        """獲取包含組數與動作名稱的完整訓練紀錄"""
        stmt = (
            select(self.model)
            .where(self.model.id == session_id, self.model.user_id == user_id)
            .options(selectinload(self.model.sets).joinedload(WorkoutSet.exercise))
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_user_sessions(  # noqa: PLR0913
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
        keyword: str | None = None,
    ) -> PaginationResult[WorkoutSession]:
        """查詢使用者的歷史訓練紀錄"""

        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id)
            .options(selectinload(self.model.sets).joinedload(WorkoutSet.exercise))
        )
        start_day = self._start_tpe_calendar_date()
        if start_date:
            stmt = stmt.where(start_day >= start_date)
        if end_date:
            stmt = stmt.where(start_day <= end_date)
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(or_(self.model.title.ilike(pattern), self.model.note.ilike(pattern)))

        stmt = stmt.order_by(desc(self.model.start_time))
        raw_pagination = await self.get_with_pagination_query(stmt, page=page, per_page=per_page)
        return PaginationResult[WorkoutSession](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )
