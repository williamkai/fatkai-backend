from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.finance.models import FinanceAccount
from app.features.finance.repositories._loaders import account_scalar_opts, cc_settings_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class FinanceAccountRepository(BaseRepository[FinanceAccount]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceAccount, db=db)

    async def list_by_user(self, user_id: int) -> Sequence[FinanceAccount]:
        """列出使用者所有未刪除帳戶，不預載交易清單（效能考量）。"""
        stmt = (
            select(FinanceAccount)
            .where(FinanceAccount.user_id == user_id, FinanceAccount.deleted_at.is_(None))
            .options(*self._read_opts())
            .order_by(FinanceAccount.created_at)
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def paginate_by_user(
        self,
        user_id: int,
        page: int = 1,
        per_page: int = 50,
    ) -> PaginationResult[FinanceAccount]:
        """分頁列出使用者所有未刪除帳戶（不預載交易清單）。"""

        stmt = (
            select(FinanceAccount)
            .where(FinanceAccount.user_id == user_id, FinanceAccount.deleted_at.is_(None))
            .options(*self._read_opts())
            .order_by(FinanceAccount.created_at, FinanceAccount.id)
        )
        return await self._paginate(stmt, page=page, per_page=per_page)  # type: ignore[return-value]

    async def get_by_user_and_id(self, user_id: int, account_id: int) -> FinanceAccount | None:
        """取得使用者特定帳戶（含 credit_card_settings，排除交易清單）。"""
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.id == account_id,
                FinanceAccount.user_id == user_id,
                FinanceAccount.deleted_at.is_(None),
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> FinanceAccount | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.user_id == user_id,
                FinanceAccount.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_including_archived(self, user_id: int, account_id: int) -> FinanceAccount | None:
        """取得owner-scoped Account，不排除已封存資料。"""
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.id == account_id,
                FinanceAccount.user_id == user_id,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(self, user_id: int, account_id: int) -> FinanceAccount | None:
        """取得帳戶並鎖定資料列（SELECT FOR UPDATE），防止並發餘額競態。"""
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.id == account_id,
                FinanceAccount.user_id == user_id,
                FinanceAccount.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
            .with_for_update(of=FinanceAccount)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_including_archived_for_update(
        self,
        user_id: int,
        account_id: int,
    ) -> FinanceAccount | None:
        """鎖定owner-scoped Account，不排除已封存資料。"""
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.id == account_id,
                FinanceAccount.user_id == user_id,
            )
            .options(*self._scalar_opts())
            .with_for_update(of=FinanceAccount)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def lock_accounts_for_update_ordered(self, user_id: int, account_ids: list[int]) -> dict[int, FinanceAccount]:
        """依 account_id 升序 FOR UPDATE，避免 transfer 雙向死鎖。"""
        locked: dict[int, FinanceAccount] = {}
        for account_id in sorted(set(account_ids)):
            account = await self.get_by_user_and_id_for_update(user_id, account_id)
            if account is not None:
                locked[account_id] = account
        return locked

    async def lock_accounts_including_archived_for_update_ordered(
        self,
        user_id: int,
        account_ids: list[int],
    ) -> dict[int, FinanceAccount]:
        """依ID升序鎖定owner-scoped Account，供明確重新啟用流程使用。"""
        locked: dict[int, FinanceAccount] = {}
        for account_id in sorted(set(account_ids)):
            account = await self.get_by_user_and_id_including_archived_for_update(user_id, account_id)
            if account is not None:
                locked[account_id] = account
        return locked

    async def name_exists(self, user_id: int, name: str, exclude_id: int | None = None) -> bool:
        """檢查同一使用者是否已有同名帳戶。"""
        stmt = select(FinanceAccount.id).where(
            FinanceAccount.user_id == user_id,
            FinanceAccount.name == name,
            FinanceAccount.deleted_at.is_(None),
        )
        if exclude_id is not None:
            stmt = stmt.where(FinanceAccount.id != exclude_id)
        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def parent_ids_with_children(self, user_id: int) -> frozenset[int]:
        """回傳有至少一個未刪除子帳的父帳 ID 集合。"""
        stmt = (
            select(FinanceAccount.parent_id)
            .where(
                FinanceAccount.user_id == user_id,
                FinanceAccount.deleted_at.is_(None),
                FinanceAccount.parent_id.is_not(None),
            )
            .distinct()
        )
        result = await self.db.execute(stmt)
        return frozenset(row[0] for row in result.all() if row[0] is not None)

    async def list_children_by_parent_ids(
        self,
        user_id: int,
        parent_ids: list[int],
    ) -> dict[int, list[FinanceAccount]]:
        """回傳 {parent_id: [child, ...]}（僅直接子帳）。"""
        if not parent_ids:
            return {}
        stmt = (
            select(FinanceAccount)
            .where(
                FinanceAccount.parent_id.in_(parent_ids),
                FinanceAccount.user_id == user_id,
                FinanceAccount.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .order_by(FinanceAccount.created_at, FinanceAccount.id)
        )
        result = await self.db.execute(stmt)
        child_map: dict[int, list[FinanceAccount]] = {parent_id: [] for parent_id in parent_ids}
        for child in result.scalars().unique().all():
            if child.parent_id is not None:
                child_map.setdefault(child.parent_id, []).append(child)
        return child_map

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[FinanceAccount]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動帳戶（含軟刪除）。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者的 FinanceAccount 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    async def count_active_children(self, user_id: int, parent_id: int) -> int:
        """未刪除的直接子帳數量。"""
        stmt = select(func.count()).where(
            FinanceAccount.parent_id == parent_id,
            FinanceAccount.user_id == user_id,
            FinanceAccount.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return int(result.scalar_one())

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (
            noload(FinanceAccount.user),
            noload(FinanceAccount.transactions),
            noload(FinanceAccount.transfer_transactions),
            joinedload(FinanceAccount.credit_card_settings).options(*cc_settings_scalar_opts()),
            noload(FinanceAccount.parent),
            noload(FinanceAccount.children),
        )

    @staticmethod
    def _scalar_opts() -> LoaderOptions:
        return account_scalar_opts()
