from fastapi import APIRouter, Depends

from app.api.dependencies import require_module
from app.api.v1.endpoints.finance import accounts, budgets, categories, dashboard, goals, reports, transactions
from app.shared.constants import ModuleCode

# ─────────────────────────────────────────────────────────────────────────────
# Finance Router 組裝
# 需登入且開通 FINANCE；子路由 accounts/categories/transactions/budgets/goals/dashboard/reports
# ─────────────────────────────────────────────────────────────────────────────

finance_router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FINANCE))])

finance_router.include_router(accounts.router, prefix="/accounts", tags=["Finance - Accounts"])
finance_router.include_router(categories.router, prefix="/categories", tags=["Finance - Categories"])
finance_router.include_router(transactions.router, prefix="/transactions", tags=["Finance - Transactions"])
finance_router.include_router(budgets.router, prefix="/budgets", tags=["Finance - Budgets"])
finance_router.include_router(goals.router, prefix="/goals", tags=["Finance - Goals"])
finance_router.include_router(dashboard.router, prefix="/dashboard", tags=["Finance - Dashboard"])
finance_router.include_router(reports.router, prefix="/reports", tags=["Finance - Reports"])


def register_routes(api_router: APIRouter) -> None:
    """掛載記帳模組路由。"""
    api_router.include_router(finance_router, prefix="/finance")
