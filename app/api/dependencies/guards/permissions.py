from collections.abc import Callable

from app.api.dependencies.guards.auth import CurrentUser
from app.core.exceptions.types import AccessDeniedError
from app.shared.constants import ModuleCode


def require_module(*module_codes: ModuleCode) -> Callable:
    """要求使用者持有全部列出的 module（admin 免檢）。"""
    if not module_codes:
        raise ValueError("require_module 至少需要一個 ModuleCode")

    async def _check(current_user: CurrentUser) -> CurrentUser:
        if current_user.is_admin:
            return current_user

        for code in module_codes:
            if code.value not in current_user.active_modules:
                raise AccessDeniedError(message=f"您沒有 {code} 模組的權限")

        return current_user

    return _check
