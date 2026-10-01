from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.finance.models import FinanceBudgetItem, FinanceCategory, FinanceTransaction
from app.features.finance.repositories._loaders import category_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class FinanceCategoryRepository(BaseRepository[FinanceCategory]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceCategory, db=db)

    async def paginate_for_user(
        self,
        user_id: int,
        category_type: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> PaginationResult[FinanceCategory]:
        """分頁列出系統預設分類 + 使用者自訂分類。"""

        stmt = (
            select(FinanceCategory)
            .options(*self._read_opts())
            .where(
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
        )
        if category_type:
            stmt = stmt.where(FinanceCategory.category_type == category_type)
        stmt = stmt.order_by(
            FinanceCategory.is_system.desc(),
            FinanceCategory.sort_order,
            FinanceCategory.id,
        )
        return await self._paginate(stmt, page=page, per_page=per_page)  # type: ignore[return-value]

    async def list_system_categories(self) -> list[FinanceCategory]:
        """[分類預設] 回傳全部啟用中的系統分類，供不具備 FINANCE 權限的裝置種子本機分類表。"""
        stmt = (
            select(FinanceCategory)
            .options(*self._read_opts())
            .where(FinanceCategory.user_id.is_(None), FinanceCategory.deleted_at.is_(None))
            .order_by(FinanceCategory.category_type, FinanceCategory.sort_order, FinanceCategory.id)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().unique().all())

    async def get_by_user_and_id(self, user_id: int, category_id: int) -> FinanceCategory | None:
        """取得使用者可存取的分類（含系統分類）。"""
        stmt = (
            select(FinanceCategory)
            .options(*self._read_opts())
            .where(
                FinanceCategory.id == category_id,
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(
        self,
        user_id: int,
        category_id: int,
    ) -> FinanceCategory | None:
        """取得並鎖定使用者可存取的分類（含系統分類）。"""
        stmt = (
            select(FinanceCategory)
            .options(*category_scalar_opts())
            .where(
                FinanceCategory.id == category_id,
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
            .with_for_update(of=FinanceCategory)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_reference(
        self,
        user_id: int,
        category_id: int,
    ) -> FinanceCategory | None:
        """取得使用者可存取的分類並加 FOR KEY SHARE，供交易／預算「引用」分類使用。

        與 delete／update 路徑的 FOR UPDATE 互斥（引用期間分類不會被刪除），但多個引用者之間互相相容；
        系統分類（user_id IS NULL）被所有使用者共用，若用 FOR UPDATE 會讓全站交易排隊（N2）。
        """
        stmt = (
            select(FinanceCategory)
            .options(*category_scalar_opts())
            .where(
                FinanceCategory.id == category_id,
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
            .with_for_update(read=True, key_share=True, of=FinanceCategory)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> FinanceCategory | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(FinanceCategory)
            .options(*self._read_opts())
            .where(
                FinanceCategory.user_id == user_id,
                FinanceCategory.client_uuid == client_uuid,
            )
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def has_delete_references(self, category_id: int) -> bool:
        """確認分類是否仍被子分類、交易或預算明細引用。"""
        category_table = FinanceCategory.__table__
        transaction_table = FinanceTransaction.__table__
        budget_item_table = FinanceBudgetItem.__table__
        child_exists = (
            select(category_table.c.id)
            .where(category_table.c.parent_id == category_id, category_table.c.deleted_at.is_(None))
            .exists()
        )
        transaction_exists = (
            select(transaction_table.c.id)
            .where(
                transaction_table.c.category_id == category_id,
                transaction_table.c.deleted_at.is_(None),
            )
            .exists()
        )
        budget_item_exists = (
            select(budget_item_table.c.id).where(budget_item_table.c.category_id == category_id).exists()
        )
        stmt = select(or_(child_exists, transaction_exists, budget_item_exists))
        return bool((await self.db.execute(stmt)).scalar_one())

    async def get_by_ids_for_user(self, user_id: int, category_ids: list[int]) -> dict[int, FinanceCategory]:
        """批次查詢指定分類（含系統分類），回傳 {id: FinanceCategory} map。"""
        if not category_ids:
            return {}
        stmt = (
            select(FinanceCategory)
            .options(*self._read_opts())
            .where(
                FinanceCategory.id.in_(category_ids),
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
        )
        result = await self.db.execute(stmt)
        return {cat.id: cat for cat in result.scalars().unique().all()}

    async def get_by_ids_for_user_for_reference(
        self, user_id: int, category_ids: list[int]
    ) -> dict[int, FinanceCategory]:
        """批次查詢指定分類（含系統分類）並加 FOR KEY SHARE，與 delete_category 的 FOR UPDATE 互斥，
        避免預算建立引用到同一時間正被刪除的分類；引用者之間互相相容，不讓共用的系統分類成為
        跨使用者的序列化點（N2）。回傳 {id: FinanceCategory} map。
        依 id 升冪鎖定（比照 lock_accounts_for_update_ordered），避免多分類批次鎖定時跟其他
        請求的鎖定順序不一致造成死鎖。"""
        if not category_ids:
            return {}
        stmt = (
            select(FinanceCategory)
            .options(*category_scalar_opts())
            .where(
                FinanceCategory.id.in_(category_ids),
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
            .order_by(FinanceCategory.id)
            .with_for_update(read=True, key_share=True, of=FinanceCategory)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return {cat.id: cat for cat in result.scalars().unique().all()}

    async def list_direct_child_ids_by_parent_ids(
        self,
        user_id: int,
        parent_ids: list[int],
    ) -> dict[int, list[int]]:
        """回傳 {parent_id: [child_id, ...]}（僅一層直接子分類）。"""
        if not parent_ids:
            return {}
        stmt = (
            select(FinanceCategory.parent_id, FinanceCategory.id)
            .where(
                FinanceCategory.parent_id.in_(parent_ids),
                FinanceCategory.deleted_at.is_(None),
                or_(
                    FinanceCategory.user_id.is_(None),
                    FinanceCategory.user_id == user_id,
                ),
            )
            .order_by(FinanceCategory.sort_order, FinanceCategory.id)
        )
        result = await self.db.execute(stmt)
        child_map: dict[int, list[int]] = {parent_id: [] for parent_id in parent_ids}
        for row in result.all():
            if row.parent_id is not None:
                child_map.setdefault(row.parent_id, []).append(row.id)
        return child_map

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[FinanceCategory]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動的「使用者自訂」分類（含軟刪除）。
        故意不含系統分類（user_id is null）——系統分類另有 category_defaults 端點做全量種子，
        不是逐使用者的 cursor 同步範圍。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者自訂分類的最新 updated_at（不含系統分類，理由同上）。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    async def name_exists(
        self,
        user_id: int,
        name: str,
        category_type: str,
        parent_id: int | None,
        exclude_id: int | None = None,
    ) -> bool:
        """檢查同層是否已有相同名稱的自訂分類（系統分類不受此限制）。"""
        cond = and_(
            FinanceCategory.user_id == user_id,
            FinanceCategory.name == name,
            FinanceCategory.category_type == category_type,
            FinanceCategory.deleted_at.is_(None),
        )
        if parent_id is None:
            cond = and_(cond, FinanceCategory.parent_id.is_(None))
        else:
            cond = and_(cond, FinanceCategory.parent_id == parent_id)

        stmt = select(FinanceCategory.id).where(cond)
        if exclude_id is not None:
            stmt = stmt.where(FinanceCategory.id != exclude_id)
        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (
            joinedload(FinanceCategory.parent).options(*category_scalar_opts()),
            noload(FinanceCategory.children),
            noload(FinanceCategory.user),
            noload(FinanceCategory.transactions),
            noload(FinanceCategory.budget_items),
        )
