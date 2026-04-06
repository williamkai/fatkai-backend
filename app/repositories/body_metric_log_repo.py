# app/repositories/body_metric_log_repo.py
from datetime import date

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.types import PaginationResult
from app.models import BodyMetricLog
from app.repositories.base import BaseRepository


class BodyMetricLogRepository(BaseRepository[BodyMetricLog]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=BodyMetricLog, db=db)

    async def search_logs(
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> PaginationResult[BodyMetricLog]:
        """[搜尋] 支援日期範圍與分頁，依時間倒序"""
        stmt = select(self.model).where(self.model.user_id == user_id)

        if start_date:
            stmt = stmt.where(self.model.record_date >= start_date)
        if end_date:
            stmt = stmt.where(self.model.record_date <= end_date)

        stmt = stmt.order_by(desc(self.model.record_date))
        raw_pagination = await self.get_with_pagination_query(stmt, page=page, per_page=per_page)
        return PaginationResult[BodyMetricLog](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )

    async def get_latest_log(self, user_id: int, before_date: date | None = None) -> BodyMetricLog | None:
        """
        [輔助查詢] 取得最新的一筆紀錄，用於自動繼承身高與活動量
        """
        stmt = select(self.model).where(self.model.user_id == user_id)

        if before_date:
            stmt = stmt.where(self.model.record_date <= before_date)

        stmt = stmt.order_by(desc(self.model.record_date)).limit(1)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_date(self, user_id: int, target_date: date) -> BodyMetricLog | None:
        """檢查特定日期是否已經有紀錄"""
        stmt = select(self.model).where(
            self.model.user_id == user_id,
            self.model.record_date == target_date,
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()
