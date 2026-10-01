from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from app.features.finance.models import FinanceBudget, FinanceBudgetItem
from app.features.finance.repositories._loaders import category_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class FinanceBudgetRepository(BaseRepository[FinanceBudget]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceBudget, db=db)

    async def list_by_user(
        self,
        user_id: int,
        is_active: bool | None = None,
    ) -> Sequence[FinanceBudget]:
        """列出使用者的預算，可依啟用狀態篩選。"""
        stmt = (
            select(FinanceBudget)
            .where(FinanceBudget.user_id == user_id, FinanceBudget.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        if is_active is not None:
            stmt = stmt.where(FinanceBudget.is_active == is_active)
        stmt = stmt.order_by(FinanceBudget.created_at.desc())
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def paginate_by_user(
        self,
        user_id: int,
        is_active: bool | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> PaginationResult[FinanceBudget]:
        """分頁列出使用者的預算，可依啟用狀態篩選。"""

        stmt = (
            select(FinanceBudget)
            .where(FinanceBudget.user_id == user_id, FinanceBudget.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        if is_active is not None:
            stmt = stmt.where(FinanceBudget.is_active == is_active)
        stmt = stmt.order_by(FinanceBudget.created_at.desc(), FinanceBudget.id.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)  # type: ignore[return-value]

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> FinanceBudget | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(FinanceBudget)
            .where(
                FinanceBudget.user_id == user_id,
                FinanceBudget.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id(self, user_id: int, budget_id: int) -> FinanceBudget | None:
        """取得使用者特定預算（含 items，IDOR 防護）。"""
        stmt = (
            select(FinanceBudget)
            .where(
                FinanceBudget.id == budget_id,
                FinanceBudget.user_id == user_id,
                FinanceBudget.deleted_at.is_(None),
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_fresh(self, user_id: int, budget_id: int) -> FinanceBudget | None:
        """寫入後 readback：populate_existing 覆蓋 identity map 裡已載入的 items，
        否則 bulk delete／新增明細後回應仍是替換前的舊集合。"""
        stmt = (
            select(FinanceBudget)
            .where(
                FinanceBudget.id == budget_id,
                FinanceBudget.user_id == user_id,
                FinanceBudget.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(self, user_id: int, budget_id: int) -> FinanceBudget | None:
        """取得owner-scoped Budget row lock，等待後覆蓋identity map舊值。"""
        stmt = (
            select(FinanceBudget)
            .where(
                FinanceBudget.id == budget_id,
                FinanceBudget.user_id == user_id,
                FinanceBudget.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .with_for_update(of=FinanceBudget)
            .execution_options(populate_existing=True)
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
    ) -> PaginationResult[FinanceBudget]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動預算（含 items、含軟刪除）。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者預算的最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    async def create_item(self, budget_id: int, category_id: int, limit_amount: Decimal) -> FinanceBudgetItem:
        """新增預算分類明細。"""
        item = FinanceBudgetItem(
            budget_id=budget_id,
            category_id=category_id,
            limit_amount=limit_amount,
        )
        await self._save_to_db(instances=item)
        await self.db.refresh(item)
        return item

    async def delete_items_by_budget(self, budget_id: int) -> None:
        """刪除預算底下的所有分類明細（用於全量更新 items）。"""
        stmt = sa_delete(FinanceBudgetItem).where(FinanceBudgetItem.budget_id == budget_id)
        await self.db.execute(stmt)
        await self._save_to_db()

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (
            noload(FinanceBudget.user),
            selectinload(FinanceBudget.items).options(
                noload(FinanceBudgetItem.budget),
                joinedload(FinanceBudgetItem.category).options(*category_scalar_opts()),
            ),
        )
