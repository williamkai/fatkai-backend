from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.finance.models import FinanceTransaction
from app.features.finance.repositories._loaders import account_scalar_opts, category_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.numeric import to_decimal
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import TPE_TZ


class FinanceTransactionRepository(BaseRepository[FinanceTransaction]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceTransaction, db=db)

    async def list_by_user(  # noqa: PLR0913
        self,
        user_id: int,
        account_id: int | None = None,
        category_ids: list[int] | None = None,
        transaction_type: str | None = None,
        start_dt: datetime | None = None,
        end_dt: datetime | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[FinanceTransaction]:
        """分頁列出使用者交易，支援多條件篩選。"""
        conditions = [
            FinanceTransaction.user_id == user_id,
            FinanceTransaction.deleted_at.is_(None),
        ]
        if account_id is not None:
            conditions.append(
                or_(
                    FinanceTransaction.account_id == account_id,
                    FinanceTransaction.transfer_account_id == account_id,
                )
            )
        if category_ids is not None:
            conditions.append(FinanceTransaction.category_id.in_(category_ids))
        if transaction_type is not None:
            conditions.append(FinanceTransaction.transaction_type == transaction_type)
        if start_dt is not None:
            conditions.append(FinanceTransaction.transaction_at >= start_dt)
        if end_dt is not None:
            conditions.append(FinanceTransaction.transaction_at <= end_dt)

        stmt = (
            select(FinanceTransaction)
            .where(*conditions)
            .options(*self._read_opts())
            .order_by(desc(FinanceTransaction.transaction_at), desc(FinanceTransaction.id))
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_by_user_and_id(self, user_id: int, tx_id: int) -> FinanceTransaction | None:
        """取得使用者特定交易（IDOR 防護）。"""
        stmt = (
            select(FinanceTransaction)
            .where(
                FinanceTransaction.id == tx_id,
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.deleted_at.is_(None),
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> FinanceTransaction | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源，不重複套用餘額異動）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除。
        """
        stmt = (
            select(FinanceTransaction)
            .where(
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_fresh(self, user_id: int, tx_id: int) -> FinanceTransaction | None:
        """取得使用者特定交易並強制覆蓋 identity map 舊值（PATCH 後建 DTO 前使用，避免舊 category 等關聯殘留）。"""
        stmt = (
            select(FinanceTransaction)
            .where(
                FinanceTransaction.id == tx_id,
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(self, user_id: int, tx_id: int) -> FinanceTransaction | None:
        """取得owner-scoped active Transaction並鎖列，等待後覆蓋identity map舊值。"""
        stmt = (
            select(FinanceTransaction)
            .where(
                FinanceTransaction.id == tx_id,
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .with_for_update(of=FinanceTransaction)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_recent_by_user(self, user_id: int, limit: int = 5) -> list[FinanceTransaction]:
        """Dashboard 用：取得最近 N 筆交易。"""
        stmt = (
            select(FinanceTransaction)
            .where(
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .order_by(desc(FinanceTransaction.transaction_at), desc(FinanceTransaction.id))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().unique().all())

    async def sum_by_type_and_period(
        self,
        user_id: int,
        transaction_type: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> Decimal:
        """統計指定期間、指定類型的交易金額總和（Dashboard / 報表用）。

        期間為半開區間 [start_dt, end_dt)；end_dt 為 exclusive 上界。
        """
        stmt = select(func.coalesce(func.sum(FinanceTransaction.amount), 0)).where(
            FinanceTransaction.user_id == user_id,
            FinanceTransaction.transaction_type == transaction_type,
            FinanceTransaction.transaction_at >= start_dt,
            FinanceTransaction.transaction_at < end_dt,
            FinanceTransaction.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return to_decimal(result.scalar())

    async def sum_by_categories_grouped(
        self,
        user_id: int,
        category_ids: list[int],
        transaction_type: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> dict[int, Decimal]:
        """預算摘要批次用：一次 GROUP BY 取得所有分類的支出加總，取代 N 次單筆查詢。

        期間為半開區間 [start_dt, end_dt)；end_dt 為 exclusive 上界。
        """
        if not category_ids:
            return {}
        conditions = [
            FinanceTransaction.user_id == user_id,
            FinanceTransaction.category_id.in_(category_ids),
            FinanceTransaction.transaction_type == transaction_type,
            FinanceTransaction.transaction_at >= start_dt,
            FinanceTransaction.transaction_at < end_dt,
            FinanceTransaction.deleted_at.is_(None),
        ]
        stmt = (
            select(
                FinanceTransaction.category_id,
                func.coalesce(func.sum(FinanceTransaction.amount), 0).label("total"),
            )
            .where(*conditions)
            .group_by(FinanceTransaction.category_id)
        )
        result = await self.db.execute(stmt)
        return {row.category_id: to_decimal(row.total) for row in result.all()}

    async def sum_by_category_breakdown(
        self,
        user_id: int,
        transaction_type: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[tuple[int | None, Decimal]]:
        """報表用：各分類金額明細，回傳 [(category_id, total_amount)] 清單。

        期間為半開區間 [start_dt, end_dt)；end_dt 為 exclusive 上界。
        """
        stmt = (
            select(
                FinanceTransaction.category_id,
                func.sum(FinanceTransaction.amount).label("total"),
            )
            .where(
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.transaction_type == transaction_type,
                FinanceTransaction.transaction_at >= start_dt,
                FinanceTransaction.transaction_at < end_dt,
                FinanceTransaction.deleted_at.is_(None),
            )
            .group_by(FinanceTransaction.category_id)
            .order_by(desc("total"))
        )
        result = await self.db.execute(stmt)
        return [(row.category_id, to_decimal(row.total)) for row in result.all()]

    async def monthly_trend(
        self,
        user_id: int,
        transaction_type: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[tuple[int, int, Decimal]]:
        """報表用：月趨勢，回傳 [(year, month, total_amount)] 清單（以台北時區曆月分組）。

        期間為半開區間 [start_dt, end_dt)；end_dt 為 exclusive 上界。
        """
        # 先將 UTC timestamptz 轉為台北時區鐘面再 extract year/month，避免 UTC 月份邊界偏移
        tpe_col = func.timezone(TPE_TZ.key, FinanceTransaction.transaction_at)
        year_col = func.extract("year", tpe_col).label("yr")
        month_col = func.extract("month", tpe_col).label("mo")
        stmt = (
            select(year_col, month_col, func.sum(FinanceTransaction.amount).label("total"))
            .where(
                FinanceTransaction.user_id == user_id,
                FinanceTransaction.transaction_type == transaction_type,
                FinanceTransaction.transaction_at >= start_dt,
                FinanceTransaction.transaction_at < end_dt,
                FinanceTransaction.deleted_at.is_(None),
            )
            .group_by("yr", "mo")
            .order_by(asc("yr"), asc("mo"))
        )
        result = await self.db.execute(stmt)
        return [(int(row.yr), int(row.mo), to_decimal(row.total)) for row in result.all()]

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[FinanceTransaction]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動的交易（含軟刪除）。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者交易的最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (
            joinedload(FinanceTransaction.account).options(*account_scalar_opts()),
            joinedload(FinanceTransaction.category).options(*category_scalar_opts()),
            joinedload(FinanceTransaction.transfer_account).options(*account_scalar_opts()),
            noload(FinanceTransaction.user),
        )
