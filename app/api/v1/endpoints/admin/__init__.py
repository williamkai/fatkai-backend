from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_superuser
from app.api.v1.endpoints.admin import role, system_module, user

# ─────────────────────────────────────────────────────────────────────────────
# Admin Router 組裝
# 統一掛載 get_current_superuser；子路由 users / roles / modules
# ─────────────────────────────────────────────────────────────────────────────
admin_router = APIRouter(dependencies=[Depends(get_current_superuser)])

admin_router.include_router(user.router, prefix="/users", tags=["Admin - Users"])
admin_router.include_router(role.router, prefix="/roles", tags=["Admin - Roles"])
admin_router.include_router(system_module.router, prefix="/modules", tags=["Admin - Modules"])


def register_routes(api_router: APIRouter) -> None:
    """掛載管理後台路由。"""
    api_router.include_router(admin_router, prefix="/admin")
