from datetime import date
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core.types import PaginationResult
from app.models import DietLog
from app.repositories.base import BaseRepository
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date


class DietLogRepository(BaseRepository[DietLog]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DietLog, db=db)

    def _record_tpe_calendar_date(self) -> ColumnElement:
        """飲食紀錄在台北時區的曆日（與 API target_date 語意一致）。"""
        return timestamptz_to_tpe_calendar_date(self.model.record_at)

    async def search_logs(  # noqa: PLR0913
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
        meal_type: str | None = None,
    ) -> PaginationResult[DietLog]:
        """
        [搜尋] 支援日期範圍、餐別篩選與分頁
        """
        stmt = select(self.model).where(self.model.user_id == user_id)

        record_day = self._record_tpe_calendar_date()
        if start_date:
            stmt = stmt.where(record_day >= start_date)
        if end_date:
            stmt = stmt.where(record_day <= end_date)

        if meal_type:
            stmt = stmt.where(self.model.meal_type == meal_type)

        stmt = stmt.order_by(desc(self.model.record_at))
        raw_pagination = await self.get_with_pagination_query(stmt, page=page, per_page=per_page)
        return PaginationResult[DietLog](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )

    async def get_daily_summaries_paginated(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
        page: int,
        per_page: int,
    ) -> PaginationResult[dict[str, Any]]:
        """[資料庫層級加總] 按日分組統計並分頁"""
        record_date_col = self._record_tpe_calendar_date()
        stmt = (
            select(
                record_date_col.label("target_date"),
                func.coalesce(func.sum(self.model.logged_calories), 0).label("total_calories"),
                func.coalesce(func.sum(self.model.logged_protein), 0).label("total_protein"),
                func.coalesce(func.sum(self.model.logged_fat), 0).label("total_fat"),
                func.coalesce(func.sum(self.model.logged_carbs), 0).label("total_carbohydrates"),
                func.coalesce(func.sum(self.model.logged_sodium), 0).label("total_sodium"),
                func.count(self.model.id).label("record_count"),
            )
            .where(
                self.model.user_id == user_id,
                record_date_col >= start_date,
                record_date_col <= end_date,
            )
            .group_by(record_date_col)
            .order_by(desc(record_date_col))
        )
        raw_pagination = await self.get_with_pagination_query(stmt=stmt, page=page, per_page=per_page, as_mapping=True)
        return PaginationResult[dict[str, Any]](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )

    async def get_logs_by_date(self, user_id: int, target_date: date) -> list[DietLog]:
        """查詢指定日期的所有飲食紀錄"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self._record_tpe_calendar_date() == target_date,
            )
            .order_by(self.model.record_at)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
