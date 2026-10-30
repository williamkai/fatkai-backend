"""FinanceBudgetService lock protocol單元測試。"""

from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceBudget
from app.features.finance.repositories import (
    FinanceBudgetRepository,
    FinanceCategoryRepository,
    FinanceTransactionRepository,
)
from app.features.finance.schemas.budget_schema import BudgetCreate, BudgetItemCreate, BudgetUpdate
from app.features.finance.services.finance_budget_service import FinanceBudgetService
from app.shared.constants import FinanceBudgetPeriodType, FinanceCategoryType
from app.utils.date_utils import now_utc
from tests.support.sqlalchemy_stubs import stub_begin_nested


def _raise_db_category_fk_violation(*_args: object, **_kwargs: object) -> None:
    """模擬 create_item() 走 ORM flush 時，preflight 通過後分類被並行刪除造成的 FK 違規。"""
    raise DatabaseError() from IntegrityError("insert or update violates foreign key constraint", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_budget_given_full_replace_will_lock_budget_before_items_write() -> None:
    """Full Replace必須由owner-scoped Budget row lock序列化。"""
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    now = now_utc()
    budget = cast(
        FinanceBudget,
        SimpleNamespace(
            id=7,
            client_uuid="11111111-1111-1111-1111-111111111111",
            user_id=3,
            name="生活費",
            period_type=FinanceBudgetPeriodType.MONTHLY.value,
            billing_start_day=1,
            total_limit_amount=None,
            is_active=True,
            items=[],
            created_at=now,
            updated_at=now,
        ),
    )
    budget_repo.get_by_user_and_id_for_update = AsyncMock(return_value=budget)
    budget_repo.get_by_user_and_id_fresh = AsyncMock(return_value=budget)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    result = await service.update_budget(3, 7, BudgetUpdate.model_validate({"items": []}))

    assert result.id == 7
    budget_repo.get_by_user_and_id_for_update.assert_awaited_once_with(user_id=3, budget_id=7)
    budget_repo.delete_items_by_budget.assert_awaited_once_with(7)
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_budget_given_yearly_billing_month_above_twelve_will_reject_before_write() -> None:
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget = cast(
        FinanceBudget,
        SimpleNamespace(
            id=7,
            period_type=FinanceBudgetPeriodType.YEARLY.value,
        ),
    )
    budget_repo.get_by_user_and_id_for_update = AsyncMock(return_value=budget)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    with pytest.raises(BusinessError, match="必須介於 1~12"):
        await service.update_budget(3, 7, BudgetUpdate.model_validate({"billing_start_day": 13}))

    budget_repo.update.assert_not_awaited()
    budget_repo.delete_items_by_budget.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_budget_given_missing_replacement_category_will_reject_before_write() -> None:
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_id_for_update = AsyncMock(
        return_value=cast(FinanceBudget, SimpleNamespace(id=7, period_type=FinanceBudgetPeriodType.MONTHLY.value))
    )
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_ids_for_user_for_reference = AsyncMock(return_value={})
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})
    service = FinanceBudgetService(session, budget_repo, category_repo, AsyncMock(spec=FinanceTransactionRepository))

    with pytest.raises(NotFoundError, match="找不到分類 ID 5"):
        await service.update_budget(
            3,
            7,
            BudgetUpdate.model_validate({"name": "修改後", "items": [{"category_id": 5, "limit_amount": 100}]}),
        )

    budget_repo.update.assert_not_awaited()
    budget_repo.delete_items_by_budget.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_budget_given_category_deleted_during_race_will_raise_not_found() -> None:
    """preflight 讀到分類存在後，並行 Category delete 勝出造成 FK 違規；應回 404 而非未翻譯 500。"""
    session = AsyncMock(spec=AsyncSession)
    stub_begin_nested(session)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    budget_repo.create = AsyncMock(return_value=SimpleNamespace(id=7))
    budget_repo.create_item = AsyncMock(side_effect=_raise_db_category_fk_violation)

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_ids_for_user_for_reference = AsyncMock(return_value={5: category})
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})

    service = FinanceBudgetService(
        session,
        budget_repo,
        category_repo,
        AsyncMock(spec=FinanceTransactionRepository),
    )

    obj_in = BudgetCreate(
        name="生活費",
        total_limit_amount=None,
        items=[BudgetItemCreate(category_id=5, limit_amount=Decimal("3000"))],
    )

    with pytest.raises(NotFoundError, match="找不到分類"):
        await service.create_budget(user_id=3, obj_in=obj_in)

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_prepare_budget_items_given_items_will_lock_category_rows_for_update() -> None:
    """預算明細批次讀分類必須走 FOR UPDATE 版本，才能跟 delete_category 的
    FOR UPDATE 序列化，避免分類被同時軟刪除卻仍被新預算明細引用成孤兒資料。"""
    session = AsyncMock(spec=AsyncSession)

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_ids_for_user_for_reference = AsyncMock(return_value={5: category})
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})

    service = FinanceBudgetService(
        session,
        AsyncMock(spec=FinanceBudgetRepository),
        category_repo,
        AsyncMock(spec=FinanceTransactionRepository),
    )
    items = [BudgetItemCreate(category_id=5, limit_amount=Decimal("3000"))]

    await service._prepare_budget_items(user_id=3, items=items)

    category_repo.get_by_ids_for_user_for_reference.assert_awaited_once_with(3, [5])
    category_repo.get_by_ids_for_user.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_budget_given_refetch_returns_none_will_not_commit() -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    session = AsyncMock(spec=AsyncSession)
    stub_begin_nested(session)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    budget_repo.create = AsyncMock(return_value=SimpleNamespace(id=7))
    budget_repo.get_by_user_and_id_fresh = AsyncMock(return_value=None)

    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    obj_in = BudgetCreate(name="生活費", total_limit_amount=None, items=[])

    with pytest.raises(NotFoundError, match="找不到該預算"):
        await service.create_budget(user_id=3, obj_in=obj_in)

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_budget_given_refetch_returns_none_will_raise_not_found_and_not_commit() -> None:
    """update_budget先前對refetch缺None檢查會直接pydantic崩潰；
    修復後須在commit前明確拋NotFoundError，不留下durable寫入卻回未包裝錯誤。"""
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    now = now_utc()
    budget = cast(
        FinanceBudget,
        SimpleNamespace(
            id=7,
            user_id=3,
            period_type=FinanceBudgetPeriodType.MONTHLY.value,
            billing_start_day=1,
            items=[],
            created_at=now,
            updated_at=now,
        ),
    )
    budget_repo.get_by_user_and_id_for_update = AsyncMock(return_value=budget)
    budget_repo.get_by_user_and_id_fresh = AsyncMock(return_value=None)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    with pytest.raises(NotFoundError, match="找不到該預算"):
        await service.update_budget(3, 7, BudgetUpdate.model_validate({"items": []}))

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_budget_given_items_only_will_touch_updated_at() -> None:
    """只傳 items（無其他欄位變更）時 update_data 會是空字典；必須明確灌 updated_at，
    否則之後接上 /sync，只改預算明細這種變化其他裝置永遠偵測不到。"""
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    now = now_utc()
    budget = cast(
        FinanceBudget,
        SimpleNamespace(
            id=7,
            client_uuid="11111111-1111-1111-1111-111111111111",
            user_id=3,
            name="生活費",
            period_type=FinanceBudgetPeriodType.MONTHLY.value,
            billing_start_day=1,
            total_limit_amount=None,
            is_active=True,
            items=[],
            created_at=now,
            updated_at=now,
        ),
    )
    budget_repo.get_by_user_and_id_for_update = AsyncMock(return_value=budget)
    budget_repo.get_by_user_and_id_fresh = AsyncMock(return_value=budget)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    await service.update_budget(3, 7, BudgetUpdate.model_validate({"items": []}))

    budget_repo.update.assert_awaited_once()
    call_args = budget_repo.update.await_args
    assert call_args is not None
    assert call_args.args[0] == 7
    assert set(call_args.args[1].keys()) == {"updated_at"}
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_budget_given_existing_budget_will_soft_delete_and_commit() -> None:
    """刪除預算改軟刪除，明細仍整批硬刪除（明細非獨立同步實體）。"""
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget = cast(FinanceBudget, SimpleNamespace(id=7, user_id=3))
    budget_repo.get_by_user_and_id_for_update = AsyncMock(return_value=budget)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    result = await service.delete_budget(user_id=3, budget_id=7)

    assert result is True
    budget_repo.delete_items_by_budget.assert_awaited_once_with(7)
    budget_repo.soft_delete.assert_awaited_once_with(7)
    session.commit.assert_awaited_once()


def _summary_budget(*, total_limit: Decimal | None) -> FinanceBudget:
    now = now_utc()
    return cast(
        FinanceBudget,
        SimpleNamespace(
            id=7,
            client_uuid="11111111-1111-1111-1111-111111111111",
            user_id=3,
            name="生活費",
            period_type=FinanceBudgetPeriodType.MONTHLY.value,
            billing_start_day=1,
            total_limit_amount=total_limit,
            is_active=True,
            items=[],
            created_at=now,
            updated_at=now,
        ),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_build_summary_given_budget_without_items_will_count_all_expense_against_total_limit() -> None:
    """沒有分類明細的 Budget，總上限涵蓋該期全部支出，不再回報 total_spent=0。"""
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.sum_by_type_and_period = AsyncMock(return_value=Decimal("1200"))
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})
    transaction_repo.sum_by_categories_grouped = AsyncMock(return_value={})
    service = FinanceBudgetService(
        AsyncMock(spec=AsyncSession), AsyncMock(spec=FinanceBudgetRepository), category_repo, transaction_repo
    )

    summary = await service._build_summary(3, _summary_budget(total_limit=Decimal("1000")))

    assert summary.total_spent == Decimal("1200")
    assert summary.total_remaining == Decimal("-200")
    assert summary.is_over_total is True
    assert summary.items == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_build_summary_given_budget_without_items_and_no_total_limit_will_skip_expense_query() -> None:
    """既沒有分類明細也沒有總上限時沒有可比較的對象，不需要多查一次全部支出。"""
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})
    transaction_repo.sum_by_categories_grouped = AsyncMock(return_value={})
    service = FinanceBudgetService(
        AsyncMock(spec=AsyncSession), AsyncMock(spec=FinanceBudgetRepository), category_repo, transaction_repo
    )

    summary = await service._build_summary(3, _summary_budget(total_limit=None))

    assert summary.total_spent == Decimal("0")
    transaction_repo.sum_by_type_and_period.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_active_summaries_given_many_budgets_in_same_period_will_query_children_and_spent_once() -> None:
    """Dashboard 不再逐筆預算查詢；子分類與同期間支出加總各只查一次，且各預算仍得到正確金額。"""
    now = now_utc()

    def _budget(budget_id: int, category_id: int, limit: str) -> FinanceBudget:
        return cast(
            FinanceBudget,
            SimpleNamespace(
                id=budget_id,
                client_uuid=f"11111111-1111-1111-1111-11111111111{budget_id}",
                user_id=3,
                name=f"預算{budget_id}",
                period_type=FinanceBudgetPeriodType.MONTHLY.value,
                billing_start_day=1,
                total_limit_amount=None,
                is_active=True,
                items=[
                    SimpleNamespace(
                        id=budget_id,
                        category_id=category_id,
                        limit_amount=Decimal(limit),
                        category=SimpleNamespace(
                            id=category_id,
                            name=f"分類{category_id}",
                            category_type="expense",
                            icon=None,
                            parent_id=None,
                        ),
                    )
                ],
                created_at=now,
                updated_at=now,
            ),
        )

    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.list_by_user = AsyncMock(
        return_value=[_budget(1, 10, "100"), _budget(2, 11, "50"), _budget(3, 12, "80")]
    )
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.list_direct_child_ids_by_parent_ids = AsyncMock(return_value={})
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.sum_by_categories_grouped = AsyncMock(
        return_value={10: Decimal("30"), 11: Decimal("70"), 12: Decimal("0")}
    )
    service = FinanceBudgetService(AsyncMock(spec=AsyncSession), budget_repo, category_repo, transaction_repo)

    summaries = await service.list_active_summaries(3)

    category_repo.list_direct_child_ids_by_parent_ids.assert_awaited_once()
    transaction_repo.sum_by_categories_grouped.assert_awaited_once()
    assert [summary.items[0].spent_amount for summary in summaries] == [Decimal("30"), Decimal("70"), Decimal("0")]
    assert [summary.items[0].is_over_budget for summary in summaries] == [False, True, False]


def _budget_read_row(budget_id: int = 7) -> FinanceBudget:
    """BudgetRead.model_validate 可用的假預算。"""
    now = now_utc()
    return cast(
        FinanceBudget,
        SimpleNamespace(
            id=budget_id,
            client_uuid="11111111-1111-1111-1111-111111111111",
            user_id=3,
            name="生活費",
            period_type=FinanceBudgetPeriodType.MONTHLY.value,
            billing_start_day=1,
            total_limit_amount=None,
            is_active=True,
            items=[],
            created_at=now,
            updated_at=now,
        ),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_budget_given_existing_client_uuid_will_return_existing_without_write() -> None:
    """冪等重送：client_uuid 已存在 → 回既有預算，不跑分類 preflight、不 INSERT、不 commit。"""
    session = AsyncMock(spec=AsyncSession)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(return_value=_budget_read_row(7))
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    service = FinanceBudgetService(session, budget_repo, category_repo, AsyncMock(spec=FinanceTransactionRepository))

    result = await service.create_budget(
        user_id=3,
        obj_in=BudgetCreate(
            name="生活費",
            total_limit_amount=None,
            items=[BudgetItemCreate(category_id=5, limit_amount=Decimal("3000"))],
        ),
    )

    assert result.id == 7
    category_repo.get_by_ids_for_user_for_reference.assert_not_awaited()
    budget_repo.create.assert_not_awaited()
    budget_repo.create_item.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_budget_given_integrity_error_and_client_uuid_hit_will_return_existing() -> None:
    """INSERT 撞 client_uuid 唯一約束後回查命中：回既有預算，不建立明細、不 commit。"""
    session = AsyncMock(spec=AsyncSession)
    stub_begin_nested(session)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, _budget_read_row(7)])
    budget_repo.create = AsyncMock(side_effect=_raise_db_category_fk_violation)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    result = await service.create_budget(
        user_id=3, obj_in=BudgetCreate(name="生活費", total_limit_amount=None, items=[])
    )

    assert result.id == 7
    assert budget_repo.get_by_user_and_client_uuid.await_count == 2
    budget_repo.create_item.assert_not_awaited()
    session.commit.assert_not_awaited()
