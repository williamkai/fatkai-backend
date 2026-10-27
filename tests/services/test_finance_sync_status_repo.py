from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceBudgetRepository,
    FinanceCategoryRepository,
    FinanceGoalRepository,
    FinanceSyncStatusRepo,
    FinanceTransactionRepository,
)


def _repo(  # noqa: PLR0913
    account_at: datetime | None,
    category_at: datetime | None,
    budget_at: datetime | None = None,
    goal_at: datetime | None = None,
    transaction_at: datetime | None = None,
) -> FinanceSyncStatusRepo:
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_latest_updated_at = AsyncMock(return_value=account_at)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_latest_updated_at = AsyncMock(return_value=category_at)
    budget_repo = AsyncMock(spec=FinanceBudgetRepository)
    budget_repo.get_latest_updated_at = AsyncMock(return_value=budget_at)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.get_latest_updated_at = AsyncMock(return_value=goal_at)
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.get_latest_updated_at = AsyncMock(return_value=transaction_at)
    return FinanceSyncStatusRepo(
        account_repo=account_repo,
        category_repo=category_repo,
        budget_repo=budget_repo,
        goal_repo=goal_repo,
        transaction_repo=transaction_repo,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_only_account_has_value_will_return_it() -> None:
    expected = datetime(2026, 7, 30, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=expected, category_at=None)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result == expected


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_multiple_entities_will_return_max() -> None:
    older = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    newer = datetime(2026, 7, 30, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=older, category_at=newer)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result == newer


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_budget_has_latest_value_will_return_it() -> None:
    older = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    newest = datetime(2026, 8, 1, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=older, category_at=older, budget_at=newest)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result == newest


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_goal_has_latest_value_will_return_it() -> None:
    older = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    newest = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=older, category_at=older, budget_at=older, goal_at=newest)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result == newest


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_transaction_has_latest_value_will_return_it() -> None:
    older = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    newest = datetime(2026, 8, 3, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=older, category_at=older, budget_at=older, goal_at=older, transaction_at=newest)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result == newest


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_no_finance_data_will_return_none() -> None:
    repo = _repo(account_at=None, category_at=None)

    result = await repo.get_latest_updated_at(user_id=1)

    assert result is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_breakdown_given_multiple_tables_will_return_each_independently() -> None:
    """五張表各自的時間要原樣回傳，不能被彼此蓋過——這是前端逐表比對游標的資料來源。"""
    account_at = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    category_at = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)
    budget_at = None
    goal_at = datetime(2026, 7, 23, 12, 0, 0, tzinfo=UTC)
    transaction_at = datetime(2026, 8, 1, 12, 0, 0, tzinfo=UTC)
    repo = _repo(
        account_at=account_at,
        category_at=category_at,
        budget_at=budget_at,
        goal_at=goal_at,
        transaction_at=transaction_at,
    )

    result = await repo.get_latest_updated_at_breakdown(user_id=1)

    assert result == {
        "account": account_at,
        "category": category_at,
        "budget": budget_at,
        "goal": goal_at,
        "transaction": transaction_at,
    }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_breakdown_given_no_data_returns_all_none() -> None:
    repo = _repo(account_at=None, category_at=None)

    result = await repo.get_latest_updated_at_breakdown(user_id=1)

    assert result == {
        "account": None,
        "category": None,
        "budget": None,
        "goal": None,
        "transaction": None,
    }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_latest_updated_at_given_breakdown_will_derive_max() -> None:
    """get_latest_updated_at 現在是 breakdown 的衍生值，兩支要對得起來，不能各自查一次資料庫。"""
    older = datetime(2026, 7, 20, 12, 0, 0, tzinfo=UTC)
    newest = datetime(2026, 8, 3, 12, 0, 0, tzinfo=UTC)
    repo = _repo(account_at=older, category_at=older, budget_at=older, goal_at=older, transaction_at=newest)

    breakdown = await repo.get_latest_updated_at_breakdown(user_id=1)
    result = await repo.get_latest_updated_at(user_id=1)

    assert result == max(v for v in breakdown.values() if v is not None)
    assert result == newest
