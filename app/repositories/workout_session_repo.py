# app/repositories/workout_session_repo.py
from datetime import date
from typing import Any

from sqlalchemy import desc, select, or_, cast, Date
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

    async def search_user_sessions(
            self,
            user_id: int,
            page: int,
            size: int,
            start_date: date | None = None,  # 👈 新增可選日期
            end_date: date | None = None,  # 👈 新增可選日期
            keyword: str | None = None  # 👈 新增可選關鍵字
    ) -> dict[str, Any]:
        """查詢使用者的歷史訓練紀錄 (支援日期區間與模糊搜尋)"""

        # 1. 基礎查詢 (基底)
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id)
            .options(selectinload(self.model.sets).joinedload(WorkoutSet.exercise))
        )

        # 2. 處理日期區間過濾 (因為 start_time 是 datetime，所以要 cast 成 Date 來比較)
        if start_date:
            stmt = stmt.where(cast(self.model.start_time, Date) >= start_date)
        if end_date:
            stmt = stmt.where(cast(self.model.start_time, Date) <= end_date)

        # 3. 處理模糊搜尋 (Title 標題 或 Note 心得)
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.title.ilike(pattern),
                    self.model.note.ilike(pattern)
                )
            )

        # 4. 排序 (最新的在最上面)
        stmt = stmt.order_by(desc(self.model.start_time))

        return await self.get_with_pagination_query(stmt, page, size)

