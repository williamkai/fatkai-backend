"""FinanceBudgetService lock protocol單元測試。"""

from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError
from app.features.finance.models import FinanceBudget
from app.features.finance.repositories import (
    FinanceBudgetRepository,
    FinanceCategoryRepository,
    FinanceTransactionRepository,
)
from app.features.finance.schemas.budget_schema import BudgetUpdate
from app.features.finance.services.finance_budget_service import FinanceBudgetService
from app.shared.constants import FinanceBudgetPeriodType
from app.utils.date_utils import now_utc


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
