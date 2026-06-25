"""記帳（Finance）API 路由彙整。

掛載於 /v1/finance（見 api/v1/api.py）。所有子路由需登入且開通 ModuleCode.FINANCE。

子路由對照：
  /accounts      → FinanceAccountService（帳戶與信用卡設定）
  /categories    → FinanceCategoryService（系統預設 + 自訂收支分類）
  /transactions  → FinanceTransactionService（流水；維護帳戶餘額與目標進度）
  /budgets       → FinanceBudgetService（預算模板與本期摘要）
  /goals         → FinanceGoalService（財務目標 CRUD）
  /dashboard     → GetFinanceDashboardUseCase（首頁聚合）
  /reports       → GetFinanceReportUseCase（月報、趨勢）

詳見 app/features/finance/ 與 app/api/v1/docs/finance_doc.py。
"""

from fastapi import APIRouter, Depends

from app.api.dependencies import require_module
from app.api.v1.endpoints.finance import accounts, budgets, categories, dashboard, goals, reports, transactions
from app.shared.constants import ModuleCode

finance_router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FINANCE))])

finance_router.include_router(accounts.router, prefix="/accounts", tags=["Finance - Accounts"])
finance_router.include_router(categories.router, prefix="/categories", tags=["Finance - Categories"])
finance_router.include_router(transactions.router, prefix="/transactions", tags=["Finance - Transactions"])
finance_router.include_router(budgets.router, prefix="/budgets", tags=["Finance - Budgets"])
finance_router.include_router(goals.router, prefix="/goals", tags=["Finance - Goals"])
finance_router.include_router(dashboard.router, prefix="/dashboard", tags=["Finance - Dashboard"])
finance_router.include_router(reports.router, prefix="/reports", tags=["Finance - Reports"])
