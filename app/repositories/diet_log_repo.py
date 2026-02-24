from datetime import date
from typing import Any

from sqlalchemy import Date, cast, desc, select

from app.models import DietLog
from app.repositories.base import BaseRepository


class DietLogRepository(BaseRepository[DietLog]):
    def __init__(self, db):
        super().__init__(model=DietLog, db=db)

    async def search_logs(  # noqa: PLR0913
        self,
        user_id: int,
        page: int,
        per_page: int,           # 👈 size 改為 per_page
        start_date: date | None = None,
        end_date: date | None = None,
        meal_type: int | None = None, # 👈 新增餐別篩選
    ) -> dict[str, Any]:
        """
        [搜尋] 支援日期範圍、餐別篩選與分頁
        """
        stmt = select(self.model).where(self.model.user_id == user_id)

        # 1. 日期範圍過濾 (Optional)
        if start_date:
            stmt = stmt.where(cast(self.model.record_at, Date) >= start_date)
        if end_date:
            stmt = stmt.where(cast(self.model.record_at, Date) <= end_date)

        # 2. 餐別過濾 (Optional)
        if meal_type:
            stmt = stmt.where(self.model.meal_type == meal_type)

        # 3. 排序 (最新的在最上面)
        stmt = stmt.order_by(desc(self.model.record_at))

        # 4. 分頁 (轉接給 BaseRepo 的 size 參數)
        return await self.get_with_pagination_query(stmt, page=page, per_page=per_page)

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
