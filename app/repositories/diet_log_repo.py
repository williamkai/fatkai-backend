from datetime import date
from typing import Any

from sqlalchemy import Date, cast, desc, select

from app.models import DietLog
from app.repositories.base import BaseRepository


class DietLogRepository(BaseRepository[DietLog]):
    def __init__(self, db):
        super().__init__(model=DietLog, db=db)

    async def search_by_date_range(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
        page: int,
        size: int
    ) -> dict[str, Any]:
        """查詢特定日期範圍內的飲食紀錄"""
        stmt = (
            select(self.model)
            # 使用 cast 忽略具體時間，只比對日期
            .where(
                self.model.user_id == user_id,
                cast(self.model.record_at, Date) >= start_date,
                cast(self.model.record_at, Date) <= end_date
            )
            .order_by(desc(self.model.record_at))
        )
        return await self.get_with_pagination_query(stmt, page, size)

    async def get_logs_by_range_unpaginated(self, user_id: int, start_date: date, end_date: date) -> list[DietLog]:
        """[內部統計用] 取得特定範圍內的所有紀錄，不分頁"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                cast(self.model.record_at, Date) >= start_date,  # 👈 改為範圍
                cast(self.model.record_at, Date) <= end_date
            )
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
