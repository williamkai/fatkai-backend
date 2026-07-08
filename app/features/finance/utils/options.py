"""記帳靜態選項組裝（無 DB）。"""

from app.features.finance.schemas.options_schema import FinanceOptionsRead
from app.shared.constants import (
    FinanceAccountNature,
    FinanceAccountType,
    FinanceBudgetPeriodType,
    FinanceCategoryType,
    FinanceGoalStatus,
    FinanceTransactionType,
)


def build_finance_options() -> FinanceOptionsRead:
    """從常數組裝記帳選項列表（無 DB）。"""
    return FinanceOptionsRead(
        account_types=[t.value for t in FinanceAccountType],
        account_natures=[n.value for n in FinanceAccountNature],
        category_types=[t.value for t in FinanceCategoryType],
        transaction_types=[t.value for t in FinanceTransactionType],
        budget_period_types=[t.value for t in FinanceBudgetPeriodType],
        goal_statuses=[s.value for s in FinanceGoalStatus],
    )
