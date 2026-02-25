from fastapi import APIRouter, Depends

from app.api.dependencies.auth import get_current_superuser
from app.api.v1.endpoints.admin import role, system_module, user

# 建立一個 Admin 專用的總 Router
# 🔥 重點：在這裡統一掛載 `get_current_superuser` 依賴
# 這樣底下的 user, role, module 都不用各自寫 depends 了！
admin_router = APIRouter(dependencies=[Depends(get_current_superuser)])

# 掛載子路由
admin_router.include_router(user.router, prefix="/users", tags=["Admin - Users"])
admin_router.include_router(role.router, prefix="/roles", tags=["Admin - Roles"])
admin_router.include_router(system_module.router, prefix="/modules", tags=["Admin - Modules"])
