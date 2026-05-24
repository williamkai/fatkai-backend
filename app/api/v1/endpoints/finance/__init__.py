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

詳見專案根 docs/finance-module.md。
"""

from fastapi import APIRouter

from .accounts import router as accounts_router
from .budgets import router as budgets_router
from .categories import router as categories_router
from .dashboard import router as dashboard_router
from .goals import router as goals_router
from .reports import router as reports_router
from .transactions import router as transactions_router

router = APIRouter()
router.include_router(accounts_router, prefix="/accounts", tags=["Finance - Accounts"])
router.include_router(categories_router, prefix="/categories", tags=["Finance - Categories"])
router.include_router(transactions_router, prefix="/transactions", tags=["Finance - Transactions"])
router.include_router(budgets_router, prefix="/budgets", tags=["Finance - Budgets"])
router.include_router(goals_router, prefix="/goals", tags=["Finance - Goals"])
router.include_router(dashboard_router, prefix="/dashboard", tags=["Finance - Dashboard"])
router.include_router(reports_router, prefix="/reports", tags=["Finance - Reports"])
