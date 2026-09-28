from datetime import date, datetime
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.features.health.models import BodyMetricLog
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class BodyMetricLogRepository(BaseRepository[BodyMetricLog]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=BodyMetricLog, db=db)

    async def get_by_id(self, record_id: int) -> BodyMetricLog | None:
        """覆寫：BodyMetricRead 僅用 scalar 欄位，不預載 user。"""
        stmt = select(self.model).where(self.model.id == record_id).options(*self._read_opts())
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(self, user_id: int, record_id: int) -> BodyMetricLog | None:
        """依owner鎖定BodyMetric row，供PATCH以fresh state合併衍生欄位。"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.id == record_id,
            )
            .options(*self._read_opts())
            .with_for_update(of=self.model)
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_logs(
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> PaginationResult[BodyMetricLog]:
        """[搜尋] 支援日期範圍與分頁，依時間倒序"""
        stmt = select(self.model).where(self.model.user_id == user_id).options(*self._read_opts())

        if start_date:
            stmt = stmt.where(self.model.record_date >= start_date)
        if end_date:
            stmt = stmt.where(self.model.record_date <= end_date)

        stmt = stmt.order_by(desc(self.model.record_date))
        stmt = self._filter_not_deleted(stmt)
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_latest_log(self, user_id: int, before_date: date | None = None) -> BodyMetricLog | None:
        """
        [輔助查詢] 取得最新的一筆紀錄，用於自動繼承身高與活動量
        """
        stmt = select(self.model).where(self.model.user_id == user_id).options(*self._read_opts())

        if before_date:
            stmt = stmt.where(self.model.record_date <= before_date)

        stmt = stmt.order_by(desc(self.model.record_date)).limit(1)
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_date(self, user_id: int, target_date: date) -> BodyMetricLog | None:
        """檢查特定日期是否已經有紀錄"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.record_date == target_date,
            )
            .options(*self._read_opts())
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> BodyMetricLog | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_logs_in_range_asc(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
    ) -> list[BodyMetricLog]:
        """區間內所有體態紀錄（升序），供綜合分析有效區間與體重摘要。"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.record_date >= start_date,
                self.model.record_date <= end_date,
            )
            .options(*self._read_opts())
            .order_by(self.model.record_date.asc())
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_logs_up_to_asc(self, user_id: int, end_date: date) -> list[BodyMetricLog]:
        """end_date（含）以前所有體態紀錄（升序），供 LOCF 目標熱量。"""
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.record_date <= end_date,
            )
            .options(*self._read_opts())
            .order_by(self.model.record_date.asc())
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[BodyMetricLog]:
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
        """[PWA 同步檢查點] 這個使用者的 BodyMetricLog 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    @staticmethod
    def _read_opts() -> LoaderOptions:
        """BodyMetricRead 僅用 scalar，不預載 user。"""
        return (noload(BodyMetricLog.user),)
