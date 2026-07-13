from pydantic import Field

from app.features.finance.schemas.account_schema import AccountRead
from app.features.finance.schemas.budget_schema import BudgetSummaryRead
from app.features.finance.schemas.goal_schema import GoalRead
from app.features.finance.schemas.transaction_schema import TransactionRead
from app.shared.base_schema import AutoSchema
from app.shared.numeric import ApiDecimal


class FinanceDashboard(AutoSchema):
    """[儀表板] 財務整合概覽"""

    net_worth: ApiDecimal = Field(..., description="淨資產 = 資產帳戶總和 - 負債帳戶總和")
    monthly_income: ApiDecimal = Field(..., description="本月收入合計")
    monthly_expense: ApiDecimal = Field(..., description="本月支出合計")
    monthly_balance: ApiDecimal = Field(..., description="本月結餘（收入 - 支出）")
    accounts: list[AccountRead] = Field(default_factory=list, description="所有帳戶列表")
    recent_transactions: list[TransactionRead] = Field(default_factory=list, description="最近 5 筆交易")
    active_budgets: list[BudgetSummaryRead] = Field(default_factory=list, description="啟用中預算的本期摘要")
    active_goals: list[GoalRead] = Field(default_factory=list, description="進行中的財務目標")
