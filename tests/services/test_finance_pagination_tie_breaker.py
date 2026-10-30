# tests/services/test_finance_pagination_tie_breaker.py
"""Account／Budget／Goal 分頁需要 id tie-breaker 才能形成 total order。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceBudgetRepository,
    FinanceGoalRepository,
)
from app.models import FinanceAccount as _FinanceAccount  # noqa: F401  # 觸發ORM mapper完整註冊


def _db_result() -> AsyncMock:
    result = MagicMock(spec=Result)
    result.scalars.return_value.unique.return_value.all.return_value = []
    result.mappings.return_value.all.return_value = []
    result.scalar.return_value = 0
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


def _order_by_clause(compiled_sql: str) -> str:
    return compiled_sql.split("ORDER BY", 1)[1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_account_paginate_by_user_given_same_created_at_will_order_by_created_at_then_id() -> None:
    db = _db_result()

    await FinanceAccountRepository(db).paginate_by_user(user_id=1, page=1, per_page=20)

    order_by = _order_by_clause(str(db.execute.await_args_list[-1].args[0]))
    assert order_by.index("finance_accounts.created_at") < order_by.index("finance_accounts.id")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_budget_paginate_by_user_given_same_created_at_will_order_by_created_at_then_id() -> None:
    db = _db_result()

    await FinanceBudgetRepository(db).paginate_by_user(user_id=1, page=1, per_page=20)

    order_by = _order_by_clause(str(db.execute.await_args_list[-1].args[0]))
    assert order_by.index("finance_budgets.created_at") < order_by.index("finance_budgets.id")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goal_paginate_by_user_given_same_created_at_will_order_by_created_at_then_id() -> None:
    db = _db_result()

    await FinanceGoalRepository(db).paginate_by_user(user_id=1, page=1, per_page=20)

    order_by = _order_by_clause(str(db.execute.await_args_list[-1].args[0]))
    assert order_by.index("finance_goals.created_at") < order_by.index("finance_goals.id")
