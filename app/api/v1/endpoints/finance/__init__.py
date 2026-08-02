from fastapi import APIRouter, Depends

from app.api.dependencies import require_module
from app.api.v1.endpoints.finance import (
    accounts,
    budgets,
    categories,
    category_defaults,
    dashboard,
    goals,
    reports,
    transactions,
)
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

# 系統預設分類清單：只需要登入，刻意不掛在 finance_router 底下——Local-Only 強制模式（無 FINANCE 權限）
# 的裝置也要能讀到，才能讓本機種子分類跟伺服器系統分類保持一致，見 category_defaults.py。
category_defaults_router = APIRouter()
category_defaults_router.include_router(
    category_defaults.router, prefix="/category-defaults", tags=["Finance - Category Defaults"]
)


def register_routes(api_router: APIRouter) -> None:
    """掛載記帳模組路由。"""
    api_router.include_router(finance_router, prefix="/finance")
    api_router.include_router(category_defaults_router, prefix="/finance")
