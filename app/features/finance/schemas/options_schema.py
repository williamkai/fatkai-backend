from app.shared.base_schema import AutoSchema
from app.shared.constants import (
    FinanceAccountNature,
    FinanceAccountType,
    FinanceBudgetPeriodType,
    FinanceCategoryType,
    FinanceGoalStatus,
    FinanceTransactionType,
)


class FinanceOptionsRead(AutoSchema):
    """記帳模組靜態選項（對應 shared.constants 中的 Finance StrEnum）"""

    account_types: list[str]
    account_natures: list[str]
    category_types: list[str]
    transaction_types: list[str]
    budget_period_types: list[str]
    goal_statuses: list[str]


def build_finance_options() -> FinanceOptionsRead:
    """從常數組裝記帳選項列表（無 DB）"""
    return FinanceOptionsRead(
        account_types=[t.value for t in FinanceAccountType],
        account_natures=[n.value for n in FinanceAccountNature],
        category_types=[t.value for t in FinanceCategoryType],
        transaction_types=[t.value for t in FinanceTransactionType],
        budget_period_types=[t.value for t in FinanceBudgetPeriodType],
        goal_statuses=[s.value for s in FinanceGoalStatus],
    )
