"""GetAppOptionsUseCase 單元測試（無 DB，驗證與 shared.constants 一致）。"""

import pytest

from app.shared.constants import (
    FinanceAccountNature,
    FinanceAccountType,
    FinanceBudgetPeriodType,
    FinanceCategoryType,
    FinanceGoalStatus,
    FinanceTransactionType,
)
from app.use_cases.options import GetAppOptionsUseCase


@pytest.mark.unit
def test_execute_given_finance_constants_will_return_aligned_finance_options() -> None:
    result = GetAppOptionsUseCase().execute()
    finance = result.finance

    assert finance.account_types == [t.value for t in FinanceAccountType]
    assert finance.account_natures == [n.value for n in FinanceAccountNature]
    assert finance.category_types == [t.value for t in FinanceCategoryType]
    assert finance.transaction_types == [t.value for t in FinanceTransactionType]
    assert finance.budget_period_types == [t.value for t in FinanceBudgetPeriodType]
    assert finance.goal_statuses == [s.value for s in FinanceGoalStatus]
    assert "cash" in finance.account_types
    assert "credit_card" in finance.account_types
    assert "active" in finance.goal_statuses
