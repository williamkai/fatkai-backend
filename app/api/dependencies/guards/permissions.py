from collections.abc import Callable

from app.api.dependencies.guards.auth import CurrentUser
from app.core.exceptions.types import AccessDeniedError
from app.shared.constants import ModuleCode


def require_module(module_code: ModuleCode) -> Callable:
    async def _check(current_user: CurrentUser) -> CurrentUser:
        # 管理員無限制
        if current_user.is_admin:
            return current_user

        # 直接從 token 解析出來的 active_modules 判斷，不查 DB
        if module_code.value not in current_user.active_modules:
            raise AccessDeniedError(message=f"您沒有 {module_code} 模組的權限")

        return current_user

    return _check


async def require_admin(current_user: CurrentUser) -> CurrentUser:
    """限制僅限管理員存取。"""
    if not current_user.is_admin:
        raise AccessDeniedError(message="此操作僅限管理員")
    return current_user
