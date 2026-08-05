from datetime import datetime

from app.features.finance.repositories.finance_account_repo import FinanceAccountRepository
from app.features.finance.repositories.finance_budget_repo import FinanceBudgetRepository
from app.features.finance.repositories.finance_category_repo import FinanceCategoryRepository
from app.features.finance.repositories.finance_goal_repo import FinanceGoalRepository
from app.features.finance.repositories.finance_transaction_repo import FinanceTransactionRepository


class FinanceSyncStatusRepo:
    """[PWA 同步檢查點] 對外只有一個 ModuleCode.FINANCE，但底下有多張獨立資料表（帳戶／分類／
    交易／預算／目標）各自支援 PWA 增量同步；這裡把它們的 get_latest_updated_at 聚合成單一值
    （取 max），讓 GetSyncStatusUseCase 可以把 Finance 當成單一 repo 使用，不用另外改動
    _module_repos() 的既有 1:1 假設。目前 Account／Category／Budget／Goal／Transaction 五個子項目
    全部接上 pull-sync。"""

    def __init__(  # noqa: PLR0913
        self,
        account_repo: FinanceAccountRepository,
        category_repo: FinanceCategoryRepository,
        budget_repo: FinanceBudgetRepository,
        goal_repo: FinanceGoalRepository,
        transaction_repo: FinanceTransactionRepository,
    ) -> None:
        self.account_repo = account_repo
        self.category_repo = category_repo
        self.budget_repo = budget_repo
        self.goal_repo = goal_repo
        self.transaction_repo = transaction_repo

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        candidates = [
            await self.account_repo.get_latest_updated_at(user_id=user_id),
            await self.category_repo.get_latest_updated_at(user_id=user_id),
            await self.budget_repo.get_latest_updated_at(user_id=user_id),
            await self.goal_repo.get_latest_updated_at(user_id=user_id),
            await self.transaction_repo.get_latest_updated_at(user_id=user_id),
        ]
        non_null = [c for c in candidates if c is not None]
        return max(non_null) if non_null else None
