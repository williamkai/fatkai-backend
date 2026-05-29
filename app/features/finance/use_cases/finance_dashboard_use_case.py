"""Dashboard 聚合：需同時讀帳戶、交易加總、預算摘要與目標，故放在 use_case 而非單一 service。

注意：monthly_income/expense 為日曆月（UTC），與 FinanceBudgetService 的滾動期不同。
"""

from datetime import UTC, datetime
from decimal import Decimal

from app.features.finance.repositories.finance_transaction_repo import FinanceTransactionRepository
from app.features.finance.schemas.account_schema import AccountRead
from app.features.finance.schemas.dashboard_schema import FinanceDashboard
from app.features.finance.schemas.transaction_schema import TransactionRead
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.features.finance.services.finance_budget_service import FinanceBudgetService
from app.features.finance.services.finance_goal_service import FinanceGoalService
from app.shared.constants import FinanceAccountNature, FinanceTransactionType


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
        now = datetime.now(tz=UTC)
        month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
        month_end = datetime(
            now.year + (1 if now.month == 12 else 0),
            1 if now.month == 12 else now.month + 1,
            1,
            tzinfo=UTC,
        ).replace(second=0, microsecond=0)

        accounts_orm = await self.account_service.get_accounts_sequence(user_id)
        accounts = [AccountRead.model_validate(a) for a in accounts_orm]

        net_worth = sum(
            (a.current_balance if a.account_nature == FinanceAccountNature.ASSET.value else -a.current_balance)
            for a in accounts
        )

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

        # 透過 goal_service.list_goals() 確保綁定帳戶的目標以帳戶餘額覆蓋 current_amount
        # list_goals() 回傳 PageData[GoalRead]，取 .items 才是 list[GoalRead]
        active_goals = (await self.goal_service.list_goals(user_id=user_id, status="active")).items

        monthly_income = Decimal(str(round(monthly_income_raw, 2)))
        monthly_expense = Decimal(str(round(monthly_expense_raw, 2)))

        return FinanceDashboard(
            net_worth=Decimal(str(round(net_worth, 2))),
            monthly_income=monthly_income,
            monthly_expense=monthly_expense,
            monthly_balance=monthly_income - monthly_expense,
            accounts=accounts,
            recent_transactions=recent_transactions,
            active_budgets=active_budgets,
            active_goals=active_goals,
        )
