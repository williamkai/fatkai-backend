from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Numeric, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, noload
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Select

from app.features.nutrition.models import DietLog
from app.shared.base_repository import BaseRepository
from app.shared.numeric import decimal_round, to_decimal
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date


@dataclass(frozen=True, slots=True)
class DietDailySummaryRow:
    """每日飲食聚合列（`get_daily_summary_rows` 的回傳型別）。"""

    target_date: date
    total_calories: Decimal
    total_protein: Decimal
    total_fat: Decimal
    total_carbohydrates: Decimal
    total_sodium: Decimal
    record_count: int


class DietLogRepository(BaseRepository[DietLog]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=DietLog, db=db)

    async def get_by_id(self, record_id: int) -> DietLog | None:
        """覆寫：DietLogRead 僅用 snapshot 欄位，不預載 user / food_item。"""
        stmt = select(self.model).where(self.model.id == record_id).options(*self._read_opts())
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_user(self, log_id: int, user_id: int) -> DietLog | None:
        """取得使用者特定飲食紀錄（IDOR 防護）。"""
        stmt = (
            select(self.model).where(self.model.id == log_id, self.model.user_id == user_id).options(*self._read_opts())
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> DietLog | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id, self.model.client_uuid == client_uuid)
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[DietLog]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動紀錄。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者的 DietLog 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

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
        stmt = select(self.model).where(self.model.user_id == user_id).options(*self._read_opts())

        record_day = self._record_tpe_calendar_date()
        if start_date:
            stmt = stmt.where(record_day >= start_date)
        if end_date:
            stmt = stmt.where(record_day <= end_date)

        if meal_type:
            stmt = stmt.where(self.model.meal_type == meal_type)

        stmt = stmt.order_by(desc(self.model.record_at), desc(self.model.id))
        stmt = self._filter_not_deleted(stmt)
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_daily_summaries_paginated(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
        page: int,
        per_page: int,
    ) -> PaginationResult[dict[str, Any]]:
        """[資料庫層級加總] 按日分組統計並分頁"""
        stmt = self._daily_summary_grouped_select(user_id, start_date, end_date)
        # 依台北曆日分組，target_date 本身唯一即為全序；補主鍵排序會讓 PostgreSQL 拒絕 GROUP BY 查詢
        raw_pagination = await self.get_with_pagination_query(
            stmt=stmt, page=page, per_page=per_page, as_mapping=True, order_by_id=False
        )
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
            .options(*self._read_opts())
            .order_by(self.model.record_at)
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_daily_summary_rows(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
    ) -> list[DietDailySummaryRow]:
        """
        區間內每日聚合列（不分頁），列數 = 有紀錄的曆日數。
        區間長度上限應由 Service / API 層保證（例如 ≤ 365 曆日）。
        """
        stmt = self._daily_summary_grouped_select(user_id, start_date, end_date)
        result = await self.db.execute(stmt)
        return [
            DietDailySummaryRow(
                target_date=row["target_date"],
                total_calories=decimal_round(to_decimal(row["total_calories"]), 1),
                total_protein=decimal_round(to_decimal(row["total_protein"]), 2),
                total_fat=decimal_round(to_decimal(row["total_fat"]), 2),
                total_carbohydrates=decimal_round(to_decimal(row["total_carbohydrates"]), 2),
                total_sodium=decimal_round(to_decimal(row["total_sodium"]), 0),
                record_count=int(row["record_count"]),
            )
            for row in result.mappings().all()
        ]

    # ── 私有 ────────────────────────────────────────────────────────────────
    def _record_tpe_calendar_date(self) -> ColumnElement[date]:
        """飲食紀錄在台北時區的曆日（與 API target_date 語意一致）。"""
        return timestamptz_to_tpe_calendar_date(self.model.record_at)

    def _sum_rounded(self, col: InstrumentedAttribute[Decimal], decimals: int = 3) -> ColumnElement[Decimal]:
        return func.round(
            func.cast(func.coalesce(func.sum(col), 0), Numeric),
            decimals,
        )

    def _daily_summary_grouped_select(self, user_id: int, start_date: date, end_date: date) -> Select[Any]:
        """
        按台北曆日分組的每日加總（不含分頁）。
        分頁版與全取版共用此 Select，避免兩份 SQL 日後不同步。
        """
        record_date_col = self._record_tpe_calendar_date()
        stmt = (
            select(
                record_date_col.label("target_date"),
                self._sum_rounded(self.model.logged_calories, 1).label("total_calories"),
                self._sum_rounded(self.model.logged_protein, 2).label("total_protein"),
                self._sum_rounded(self.model.logged_fat, 2).label("total_fat"),
                self._sum_rounded(self.model.logged_carbs, 2).label("total_carbohydrates"),
                self._sum_rounded(self.model.logged_sodium, 0).label("total_sodium"),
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
        return self._filter_not_deleted(stmt)

    @staticmethod
    def _read_opts() -> LoaderOptions:
        """DietLogRead 僅用 snapshot 欄位，不預載 user / food_item。"""
        return (
            noload(DietLog.user),
            noload(DietLog.food_item),
        )
