from collections.abc import Callable

from app.api.dependencies.guards.auth import CurrentUser
from app.api.dependencies.providers.services import ModuleAvailabilityServiceDep
from app.core.exceptions.types import AccessDeniedError
from app.shared.constants import ModuleCode


def require_module(*module_codes: ModuleCode) -> Callable:
    """要求使用者持有全部列出的 module，且 module 未被全域停用（admin 皆免檢）。"""
    if not module_codes:
        raise ValueError("require_module 至少需要一個 ModuleCode")

    async def _check(current_user: CurrentUser, availability: ModuleAvailabilityServiceDep) -> CurrentUser:
        if current_user.is_admin:
            return current_user

        for code in module_codes:
            if code.value not in current_user.active_modules:
                raise AccessDeniedError(message=f"您沒有 {code} 模組的權限")

        # 授權檢查在前：未授權者一律 403，不透露模組是否維護中
        await availability.ensure_available(module_codes)
        return current_user

    return _check
