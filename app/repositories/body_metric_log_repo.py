# app/repositories/body_metric_log_repo.py
from datetime import date
from typing import Any

from sqlalchemy import Date, cast, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.body_metric_log import BodyMetricLog
from app.repositories.base import BaseRepository


class BodyMetricLogRepository(BaseRepository[BodyMetricLog]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=BodyMetricLog, db=db)

    async def search_logs(
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> dict[str, Any]:
        """[搜尋] 支援日期範圍與分頁，依時間倒序"""
        stmt = select(self.model).where(self.model.user_id == user_id)

        if start_date:
            stmt = stmt.where(cast(self.model.record_date, Date) >= start_date)
        if end_date:
            stmt = stmt.where(cast(self.model.record_date, Date) <= end_date)

        stmt = stmt.order_by(desc(self.model.record_date))
        return await self.get_with_pagination_query(stmt, page=page, per_page=per_page)

    async def get_latest_log(self, user_id: int, before_date: date | None = None) -> BodyMetricLog | None:
        """
        [輔助查詢] 取得最新的一筆紀錄，用於自動繼承身高與活動量
        """
        stmt = select(self.model).where(self.model.user_id == user_id)
        if before_date:
            # 若有提供日期，則尋找該日期「之前」的最新紀錄
            stmt = stmt.where(cast(self.model.record_date, Date) < before_date)

        stmt = stmt.order_by(desc(self.model.record_date)).limit(1)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_date(self, user_id: int, target_date: date) -> BodyMetricLog | None:
        """檢查特定日期是否已經有紀錄"""
        stmt = select(self.model).where(
            self.model.user_id == user_id, cast(self.model.record_date, Date) == target_date
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()
