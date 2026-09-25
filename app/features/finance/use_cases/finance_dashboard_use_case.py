"""Dashboard 聚合：需同時讀帳戶、交易加總、預算摘要與目標，故放在 use_case 而非單一 service。

月份邊界統一以台北時區（TPE_TZ）定義，與預算摘要、交易列表顯示一致。
"""

from datetime import datetime
from decimal import Decimal

from app.features.finance.repositories.finance_transaction_repo import FinanceTransactionRepository
from app.features.finance.schemas.account_schema import AccountRead
from app.features.finance.schemas.dashboard_schema import FinanceDashboard
from app.features.finance.schemas.transaction_schema import TransactionRead
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.features.finance.services.finance_budget_service import FinanceBudgetService
from app.features.finance.services.finance_goal_service import FinanceGoalService
from app.shared.constants import FinanceAccountNature, FinanceTransactionType
from app.shared.numeric import decimal_round
from app.utils.date_utils import TPE_TZ, now_tpe


class GetFinanceDashboardUseCase:
    """組裝 FinanceDashboard DTO；不寫入 DB。"""

    def __init__(
        self,
        account_service: FinanceAccountService,
        budget_service: FinanceBudgetService,
        transaction_repo: FinanceTransactionRepository,
        goal_service: FinanceGoalService,
    ) -> None:
        self.account_service = account_service
        self.budget_service = budget_service
        self.transaction_repo = transaction_repo
        self.goal_service = goal_service

    async def execute(self, user_id: int) -> FinanceDashboard:
        """整合帳戶淨資產、本月收支、預算進度與近期交易。"""
        month_start, month_end = self._current_tpe_month_bounds()
        accounts = await self.account_service.list_account_reads(user_id)
        net_worth = self._net_worth(accounts)

        monthly_income_raw = await self.transaction_repo.sum_by_type_and_period(
            user_id=user_id,
            transaction_type=FinanceTransactionType.INCOME.value,
            start_dt=month_start,
            end_dt=month_end,
        )
        monthly_expense_raw = await self.transaction_repo.sum_by_type_and_period(
            user_id=user_id,
            transaction_type=FinanceTransactionType.EXPENSE.value,
            start_dt=month_start,
            end_dt=month_end,
        )

        recent_txs_orm = await self.transaction_repo.get_recent_by_user(user_id=user_id, limit=5)
        recent_transactions = [TransactionRead.model_validate(tx) for tx in recent_txs_orm]

        active_budgets = await self.budget_service.list_active_summaries(user_id=user_id)

        # 使用無分頁限制的方法，避免超過 50 個 active goal 時靜默漏資料
        active_goals = await self.goal_service.list_active_goals(user_id=user_id)

        monthly_income = decimal_round(monthly_income_raw, 2)
        monthly_expense = decimal_round(monthly_expense_raw, 2)

        return FinanceDashboard(
            net_worth=decimal_round(net_worth, 2),
            monthly_income=monthly_income,
            monthly_expense=monthly_expense,
            monthly_balance=monthly_income - monthly_expense,
            accounts=accounts,
            recent_transactions=recent_transactions,
            active_budgets=active_budgets,
            active_goals=active_goals,
        )

    @staticmethod
    def _current_tpe_month_bounds() -> tuple[datetime, datetime]:
        """以台北時區曆月定義「本月」的半開區間，與預算摘要和交易列表顯示一致。"""
        now_tpe_dt = now_tpe()
        month_start = datetime(now_tpe_dt.year, now_tpe_dt.month, 1, tzinfo=TPE_TZ)
        month_end = datetime(
            now_tpe_dt.year + (1 if now_tpe_dt.month == 12 else 0),
            1 if now_tpe_dt.month == 12 else now_tpe_dt.month + 1,
            1,
            tzinfo=TPE_TZ,
        )
        return month_start, month_end

    @staticmethod
    def _net_worth(accounts: list[AccountRead]) -> Decimal:
        """淨值只計頂層 family_balance（子帳已含在母帳 family 內），負債以負數計。"""
        net_worth = Decimal("0")
        for read in accounts:
            if read.parent_id is not None:
                continue
            is_asset = read.account_nature == FinanceAccountNature.ASSET.value
            net_worth += read.family_balance if is_asset else -read.family_balance
        return net_worth
