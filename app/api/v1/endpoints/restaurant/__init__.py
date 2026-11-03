from fastapi import APIRouter

from app.api.v1.endpoints.restaurant import carts, sessions

# ─────────────────────────────────────────────────────────────────────────────
# 顧客端餐廳點餐 Router 組裝
# 刻意不掛 require_module：登入即可點餐，不以 DIET_LOG／FINANCE 為前提（決策 15）
# 後臺端點在 admin/restaurant，由 admin_router 統一套用 superuser guard
# ─────────────────────────────────────────────────────────────────────────────

restaurant_router = APIRouter()
restaurant_router.include_router(carts.router, tags=["Restaurant - Carts"])
restaurant_router.include_router(sessions.router, prefix="/sessions", tags=["Restaurant - Sessions"])


def register_routes(api_router: APIRouter) -> None:
    """掛載顧客端餐廳點餐路由。"""
    api_router.include_router(restaurant_router, prefix="/restaurant")
