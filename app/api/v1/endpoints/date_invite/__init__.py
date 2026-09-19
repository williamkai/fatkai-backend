from fastapi import APIRouter, Depends

from app.api.dependencies import require_module
from app.api.v1.endpoints.date_invite import guest, invites, locations
from app.shared.constants import ModuleCode

# ─────────────────────────────────────────────────────────────────────────────
# Date Invite Router 組裝
# owner 端（locations／invites）需登入且開通 DATE_INVITE；
# guest 端完全公開、靠 token 存取，刻意不掛 require_module（訪客沒有帳號、沒有模組）
# ─────────────────────────────────────────────────────────────────────────────

date_invite_router = APIRouter(dependencies=[Depends(require_module(ModuleCode.DATE_INVITE))])
date_invite_router.include_router(locations.router, prefix="/locations", tags=["Date Invite - Locations"])
date_invite_router.include_router(invites.router, prefix="", tags=["Date Invite - Invites"])

guest_router = APIRouter()
guest_router.include_router(guest.router, prefix="/guest", tags=["Date Invite - Guest"])


def register_routes(api_router: APIRouter) -> None:
    """掛載約會邀請模組路由。"""
    api_router.include_router(date_invite_router, prefix="/date-invites")
    api_router.include_router(guest_router, prefix="/date-invites")
