"""預算模板 CRUD 與本期執行摘要。

預算不參與交易建立流程；超支僅在 summary 以 is_over_budget 呈現。
期間邊界見 utils.budget_period.get_current_period。
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceBudget
from app.features.finance.repositories import FinanceBudgetRepository, FinanceCategoryRepository
from app.features.finance.repositories.finance_transaction_repo import FinanceTransactionRepository
from app.features.finance.schemas.budget_schema import (
    BudgetCreate,
    BudgetItemCreate,
    BudgetItemRead,
    BudgetItemSummaryRead,
    BudgetRead,
    BudgetSummaryRead,
    BudgetSyncParams,
    BudgetSyncRead,
    BudgetUpdate,
)
from app.features.finance.utils.budget_category import (
    assert_no_overlapping_budget_categories,
    build_budget_category_rollup_ids,
)
from app.features.finance.utils.budget_period import get_current_period
from app.shared.base_schema import PageData
from app.shared.constants import FinanceBudgetPeriodType, FinanceCategoryType, FinanceTransactionType
from app.shared.numeric import decimal_round
from app.utils.date_utils import TPE_TZ, now_utc


@dataclass
class _SummaryBatch:
    """多筆預算摘要共用的批次查詢結果：子分類只查一次，支出加總依「期間」各查一次。"""

    child_ids_by_parent: dict[int, list[int]]
    spent_by_period: dict[tuple[date, date], dict[int, Decimal]] = field(default_factory=dict)
    total_expense_by_period: dict[tuple[date, date], Decimal] = field(default_factory=dict)


def _period_window(budget: FinanceBudget) -> tuple[tuple[date, date], datetime, datetime]:
    """本期起訖（台北曆日）與對應的半開 datetime 區間 [start_dt, end_dt)。"""
    period_start, period_end = get_current_period(FinanceBudgetPeriodType(budget.period_type), budget.billing_start_day)
    start_dt = datetime.combine(period_start, time.min, tzinfo=TPE_TZ)
    end_dt = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=TPE_TZ)
    return (period_start, period_end), start_dt, end_dt


class FinanceBudgetService:
    def __init__(
        self,
        session: AsyncSession,
        budget_repo: FinanceBudgetRepository,
        category_repo: FinanceCategoryRepository,
        transaction_repo: FinanceTransactionRepository,
    ) -> None:
        self.session = session
        self.budget_repo = budget_repo
        self.category_repo = category_repo
        self.transaction_repo = transaction_repo

    async def create_budget(self, user_id: int, obj_in: BudgetCreate) -> BudgetRead:
        """建立預算及其分類明細（整個流程為一個原子操作）。"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在分類驗證之前——冪等重送不該再跑一次分類存在性檢查。
        existing = await self.budget_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return BudgetRead.model_validate(existing)

        prepared_items = await self._prepare_budget_items(user_id, obj_in.items)
        data = obj_in.model_dump(exclude={"items"})
        data["user_id"] = user_id
        try:
            async with self.session.begin_nested():
                budget = await self.budget_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # budget 本身沒有名稱唯一約束，IntegrityError 只可能是 client_uuid race。
                raced = await self.budget_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return BudgetRead.model_validate(raced)
            raise
        await self._create_budget_items_uncommitted(budget.id, prepared_items)

        refreshed = await self.budget_repo.get_by_user_and_id_fresh(user_id, budget.id)
        if not refreshed:
            raise NotFoundError(message="找不到該預算")
        result = BudgetRead.model_validate(refreshed)
        await self.session.commit()
        return result

    async def sync_budgets(self, user_id: int, params: BudgetSyncParams) -> PageData[BudgetSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動預算（含 items、含已刪除）。"""
        page_data_models = await self.budget_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data_models,
            [BudgetSyncRead.model_validate(m) for m in page_data_models.items],
        )

    async def list_budgets(
        self, user_id: int, is_active: bool | None = None, page: int = 1, per_page: int = 50
    ) -> PageData[BudgetRead]:
        """分頁列出預算（可依啟用狀態篩選）。"""
        result = await self.budget_repo.paginate_by_user(
            user_id=user_id, is_active=is_active, page=page, per_page=per_page
        )
        return PageData.from_pagination(
            result,
            [BudgetRead.model_validate(b) for b in result.items],
        )

    async def get_budget(self, user_id: int, budget_id: int) -> BudgetRead:
        """取得單一預算詳細資訊。"""
        budget = await self._get_authorized_budget(user_id, budget_id)
        return BudgetRead.model_validate(budget)

    async def get_budget_summary(self, user_id: int, budget_id: int) -> BudgetSummaryRead:
        """取得預算本期執行摘要（已使用金額、剩餘額度等）。"""
        budget = await self._get_authorized_budget(user_id, budget_id)
        return await self._build_summary(user_id, budget)

    async def update_budget(self, user_id: int, budget_id: int, obj_in: BudgetUpdate) -> BudgetRead:
        """修改預算基本資訊；傳入 items 時全量替換分類明細。"""
        budget = await self._get_authorized_budget_for_update(user_id, budget_id)
        self._assert_billing_start_day_for_period(budget.period_type, obj_in.billing_start_day)
        prepared_items = await self._prepare_budget_items(user_id, obj_in.items) if obj_in.items is not None else None
        update_data = obj_in.model_dump(exclude_unset=True, exclude={"items"})
        # 只改 items 時 update_data 會是空字典；明確 touch updated_at，否則 PWA 同步游標偵測不到這次異動。
        if not update_data and obj_in.items is not None:
            update_data = {"updated_at": now_utc()}
        if update_data:
            await self.budget_repo.update(budget.id, update_data)

        if prepared_items is not None:
            await self.budget_repo.delete_items_by_budget(budget.id)
            await self._create_budget_items_uncommitted(budget.id, prepared_items)

        updated = await self.budget_repo.get_by_user_and_id_fresh(user_id, budget_id)
        if updated is None:
            raise NotFoundError(message="找不到該預算")
        result = BudgetRead.model_validate(updated)
        await self.session.commit()
        return result

    async def delete_budget(self, user_id: int, budget_id: int) -> bool:
        """刪除預算（分類明細一併刪除）。"""
        budget = await self._get_authorized_budget_for_update(user_id, budget_id)
        await self.budget_repo.delete_items_by_budget(budget.id)
        await self.budget_repo.soft_delete(budget.id)
        await self.session.commit()
        return True

    async def list_active_summaries(self, user_id: int) -> list[BudgetSummaryRead]:
        """Dashboard 用：取得所有啟用中預算的本期摘要。"""
        budgets = await self.budget_repo.list_by_user(user_id=user_id, is_active=True)
        batch = await self._load_summary_batch(user_id, budgets)
        return [await self._build_summary(user_id, budget, batch=batch) for budget in budgets]

    # ── 內部輔助 ──────────────────────────────────────────────────────────────

    async def _prepare_budget_items(self, user_id: int, items: list[BudgetItemCreate]) -> list[BudgetItemCreate]:
        """批次驗證分類存在、ownership、支出類型與父子不重疊；通過後回傳原清單。"""
        if not items:
            return items

        category_ids = [item.category_id for item in items]
        category_map = await self.category_repo.get_by_ids_for_user_for_reference(user_id, category_ids)
        child_ids_by_parent = await self.category_repo.list_direct_child_ids_by_parent_ids(user_id, category_ids)
        assert_no_overlapping_budget_categories(category_ids, child_ids_by_parent)
        for item_in in items:
            if item_in.category_id not in category_map:
                raise NotFoundError(message=f"找不到分類 ID {item_in.category_id}")
            self._assert_expense_category(category_map[item_in.category_id].category_type)
        return items

    async def _create_budget_items_uncommitted(self, budget_id: int, items: list[BudgetItemCreate]) -> None:
        """寫入預算明細（僅 flush，不 commit）。preflight 通過後分類仍可能被並行刪除，故翻譯 FK 衝突為 404。"""
        try:
            for item_in in items:
                await self.budget_repo.create_item(
                    budget_id=budget_id,
                    category_id=item_in.category_id,
                    limit_amount=item_in.limit_amount,
                )
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise NotFoundError(message="找不到分類") from db_err
            raise

    async def _get_authorized_budget(self, user_id: int, budget_id: int) -> FinanceBudget:
        """取得預算並驗證所有權（IDOR 防護）。"""
        budget = await self.budget_repo.get_by_user_and_id(user_id=user_id, budget_id=budget_id)
        if not budget:
            raise NotFoundError(message="找不到該預算")
        return budget

    async def _get_authorized_budget_for_update(self, user_id: int, budget_id: int) -> FinanceBudget:
        """取得owner-scoped Budget row lock，供全量替換與刪除序列化。"""
        budget = await self.budget_repo.get_by_user_and_id_for_update(user_id=user_id, budget_id=budget_id)
        if not budget:
            raise NotFoundError(message="找不到該預算")
        return budget

    async def _load_summary_batch(self, user_id: int, budgets: Sequence[FinanceBudget]) -> _SummaryBatch:
        """Dashboard 批次：全部預算的子分類一次查完；同一期間的預算合併成一次 GROUP BY（S5）。"""
        all_category_ids = list({item.category_id for budget in budgets for item in budget.items})
        batch = _SummaryBatch(
            child_ids_by_parent=await self.category_repo.list_direct_child_ids_by_parent_ids(user_id, all_category_ids)
        )
        ids_by_period: dict[tuple[date, date], set[int]] = {}
        windows: dict[tuple[date, date], tuple[datetime, datetime]] = {}
        for budget in budgets:
            period, start_dt, end_dt = _period_window(budget)
            windows[period] = (start_dt, end_dt)
            ids = ids_by_period.setdefault(period, set())
            for item in budget.items:
                ids.update(build_budget_category_rollup_ids(item.category_id, batch.child_ids_by_parent))
        for period, ids in ids_by_period.items():
            batch.spent_by_period[period] = await self.transaction_repo.sum_by_categories_grouped(
                user_id=user_id,
                category_ids=list(ids),
                transaction_type=FinanceTransactionType.EXPENSE.value,
                start_dt=windows[period][0],
                end_dt=windows[period][1],
            )
        return batch

    async def _build_summary(
        self, user_id: int, budget: FinanceBudget, *, batch: _SummaryBatch | None = None
    ) -> BudgetSummaryRead:
        """計算本期已用 / 剩餘摘要（一次 GROUP BY 批次查詢取代 N 次單筆）。

        `batch` 由 Dashboard 預先載入；單筆摘要（None）則自行查詢。"""
        # 以台北時區的半開曆日區間查詢，避免漏掉 period_end 的最後一個 microsecond
        (period_start, period_end), start_dt, end_dt = _period_window(budget)

        budget_read = BudgetRead.model_validate(budget)

        if batch is None:
            batch = await self._load_summary_batch(user_id, [budget])
        child_ids_by_parent = batch.child_ids_by_parent
        rollup_by_item = {
            item.category_id: build_budget_category_rollup_ids(item.category_id, child_ids_by_parent)
            for item in budget_read.items
        }
        spent_map = batch.spent_by_period.get((period_start, period_end), {})

        item_summaries = [
            self._build_item_summary(item, rollup_by_item[item.category_id], spent_map) for item in budget_read.items
        ]
        total_spent = sum((summary.spent_amount for summary in item_summaries), start=Decimal("0"))
        if not item_summaries and budget.total_limit_amount is not None:
            # 沒有分類明細的 Budget：總上限涵蓋該期全部支出（Q-001），不能回報 0
            period = (period_start, period_end)
            if period not in batch.total_expense_by_period:
                batch.total_expense_by_period[period] = await self.transaction_repo.sum_by_type_and_period(
                    user_id=user_id,
                    transaction_type=FinanceTransactionType.EXPENSE.value,
                    start_dt=start_dt,
                    end_dt=end_dt,
                )
            total_spent = batch.total_expense_by_period[period]

        total_limit = budget.total_limit_amount
        total_remaining = decimal_round(total_limit - total_spent, 2) if total_limit is not None else None
        is_over_total = (total_remaining is not None) and (total_remaining < 0)

        return BudgetSummaryRead(
            budget=budget_read,
            period_start=period_start,
            period_end=period_end,
            total_limit=budget.total_limit_amount,
            total_spent=decimal_round(total_spent, 2),
            total_remaining=total_remaining,
            is_over_total=is_over_total,
            items=item_summaries,
        )

    @staticmethod
    def _build_item_summary(
        item: BudgetItemRead,
        rollup_ids: list[int],
        spent_map: dict[int, Decimal],
    ) -> BudgetItemSummaryRead:
        """單一預算項目的本期摘要；支出含子分類加總（rollup_ids）。"""
        spent = sum((spent_map.get(cid, Decimal("0")) for cid in rollup_ids), start=Decimal("0"))
        remaining = item.limit_amount - spent
        return BudgetItemSummaryRead(
            category_id=item.category_id,
            category=item.category,
            limit_amount=item.limit_amount,
            spent_amount=decimal_round(spent, 2),
            remaining_amount=decimal_round(remaining, 2),
            is_over_budget=remaining < 0,
        )

    @staticmethod
    def _assert_expense_category(category_type: str) -> None:
        """預算 item 僅允許支出分類。"""
        if category_type != FinanceCategoryType.EXPENSE.value:
            raise BusinessError(message="預算僅能綁定支出分類")

    @staticmethod
    def _assert_billing_start_day_for_period(period_type: str, billing_start_day: int | None) -> None:
        """yearly 預算的起算值必須是月份1至12。"""
        if (
            billing_start_day is not None
            and period_type == FinanceBudgetPeriodType.YEARLY.value
            and billing_start_day > 12
        ):
            raise BusinessError(message="yearly 預算的 billing_start_day 代表起算月份，必須介於 1~12")
