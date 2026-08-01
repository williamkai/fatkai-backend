"""FinanceBudgetService lock protocol單元測試。"""

from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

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


def _raise_db_category_fk_violation(*_args: object, **_kwargs: object) -> None:
    """模擬 create_item() 走 ORM flush 時，preflight 通過後分類被並行刪除造成的 FK 違規。"""
    raise DatabaseError() from IntegrityError("insert or update violates foreign key constraint", {}, Exception())


def _stub_begin_nested(session: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 create_budget 的 begin_nested 路徑使用。"""
    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    session.begin_nested = MagicMock(return_value=nested)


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
    budget_repo.get_by_user_and_id = AsyncMock(return_value=budget)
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
async def test_create_budget_given_category_deleted_during_race_will_raise_not_found() -> None:
    """M-SP2-B01-04：preflight 讀到分類存在後，並行 Category delete 勝出造成 FK 違規；應回 404 而非未翻譯 500。"""
    session = AsyncMock(spec=AsyncSession)
    _stub_begin_nested(session)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    budget_repo.create = AsyncMock(return_value=SimpleNamespace(id=7))
    budget_repo.create_item = AsyncMock(side_effect=_raise_db_category_fk_violation)

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_ids_for_user = AsyncMock(return_value={5: category})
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
async def test_create_budget_given_refetch_returns_none_will_not_commit() -> None:
    """M-SP2-B03-01：write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    session = AsyncMock(spec=AsyncSession)
    _stub_begin_nested(session)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    budget_repo.create = AsyncMock(return_value=SimpleNamespace(id=7))
    budget_repo.get_by_user_and_id = AsyncMock(return_value=None)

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
    """M-SP2-B03-01：update_budget先前對refetch缺None檢查會直接pydantic崩潰；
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
    budget_repo.get_by_user_and_id = AsyncMock(return_value=None)
    service = FinanceBudgetService(
        session,
        budget_repo,
        AsyncMock(spec=FinanceCategoryRepository),
        AsyncMock(spec=FinanceTransactionRepository),
    )

    with pytest.raises(NotFoundError, match="找不到該預算"):
        await service.update_budget(3, 7, BudgetUpdate.model_validate({"items": []}))

    session.commit.assert_not_awaited()
