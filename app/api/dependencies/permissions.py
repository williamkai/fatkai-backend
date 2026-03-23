# app/api/dependencies/permissions.py
from collections.abc import Callable

from app.api.dependencies.auth import CurrentUser
from app.core.constants import ModuleAccessStatus, ModuleCode, RoleName
from app.core.exceptions.types import AccessDeniedError


def require_module(module_code: ModuleCode) -> Callable:
    async def _check(current_user: CurrentUser) -> CurrentUser:
        # 管理員無限制
        if current_user.role_name == RoleName.ADMIN:
            return current_user

        for access in current_user.module_access:
            if access.module.code == module_code:
                if not access.module.is_active:
                    raise AccessDeniedError(message=f"模組 {module_code} 維護中")
                if access.status != ModuleAccessStatus.ACTIVE:
                    raise AccessDeniedError(message="權限未開通")
                return current_user

        raise AccessDeniedError(message=f"您沒有 {module_code} 模組的權限")

    return _check
