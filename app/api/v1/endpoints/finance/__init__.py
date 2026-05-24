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
