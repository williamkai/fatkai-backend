from collections.abc import Callable

from app.api.dependencies.auth import CurrentUser
from app.core.exceptions.types import AccessDeniedError


def require_module(module_code: str) -> Callable:
    async def _check(current_user: CurrentUser) -> CurrentUser:
        # 1. 管理員無敵
        if current_user.role_name == "admin":
            return current_user

        # 2. 檢查權限 (利用 lazy='selectin' 的 module_access)
        for access in current_user.module_access:
            if access.module.code == module_code:
                if not access.module.is_active:
                    raise AccessDeniedError(message=f"模組 {module_code} 維護中")
                if access.status != "active":
                    raise AccessDeniedError(message="權限未開通")
                return current_user

        raise AccessDeniedError(message=f"您沒有 {module_code} 模組的權限")

    return _check
