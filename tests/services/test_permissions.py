# tests/services/test_permissions.py
"""Module guard 單元測試（require_module）。"""

from unittest.mock import AsyncMock

import pytest

from app.api.dependencies.guards.permissions import require_module
from app.core.exceptions import AccessDeniedError, ModuleUnavailableError
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.shared.constants import ModuleCode, RoleName
from app.shared.security import TokenUser


def _availability(*, unavailable: bool = False) -> AsyncMock:
    svc = AsyncMock(spec=ModuleAvailabilityService)
    if unavailable:
        svc.ensure_available = AsyncMock(side_effect=ModuleUnavailableError())
    return svc


def _token(
    *,
    user_id: int = 1,
    active_modules: list[str] | None = None,
    admin: bool = False,
) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(
        user_id=user_id,
        user_uuid="u",
        jti="test-jti",
        role_name=role,
        active_modules=active_modules or [],
    )


@pytest.mark.unit
def test_require_module_given_no_codes_will_raise_value_error() -> None:
    """require_module：未傳入 module 時拋 ValueError。"""
    with pytest.raises(ValueError, match="至少需要一個"):
        require_module()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_active_module_will_return_user() -> None:
    """require_module：持有該 module 時通過。"""
    check = require_module(ModuleCode.DIET_LOG)
    user = _token(active_modules=[ModuleCode.DIET_LOG.value])

    result = await check(user, _availability())

    assert result is user


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_missing_module_will_raise_access_denied() -> None:
    """require_module：缺少 module 時拋 AccessDeniedError。"""
    check = require_module(ModuleCode.DIET_LOG)
    user = _token(active_modules=[ModuleCode.BODY_METRIC.value])

    with pytest.raises(AccessDeniedError, match="DIET_LOG"):
        await check(user, _availability())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_admin_will_bypass() -> None:
    """require_module：admin 免檢 module。"""
    check = require_module(ModuleCode.DIET_LOG)
    user = _token(admin=True, active_modules=[])

    result = await check(user, _availability())

    assert result is user


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_all_modules_will_return_user() -> None:
    """require_module：多模組全部持有時通過。"""
    check = require_module(ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC)
    user = _token(active_modules=[ModuleCode.DIET_LOG.value, ModuleCode.BODY_METRIC.value])

    result = await check(user, _availability())

    assert result is user


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_missing_one_of_many_will_raise_access_denied() -> None:
    """require_module：多模組缺任一時拋 AccessDeniedError。"""
    check = require_module(ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC)
    user = _token(active_modules=[ModuleCode.DIET_LOG.value])

    with pytest.raises(AccessDeniedError, match="BODY_METRIC"):
        await check(user, _availability())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_admin_with_many_modules_will_bypass() -> None:
    """require_module：多模組 guard 時 admin 仍免檢。"""
    check = require_module(ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC)
    user = _token(admin=True, active_modules=[])

    result = await check(user, _availability())

    assert result is user


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_disabled_module_will_raise_module_unavailable() -> None:
    """require_module：已授權但模組被全域停用時拋 ModuleUnavailableError（503）。"""
    check = require_module(ModuleCode.DIET_LOG)
    user = _token(active_modules=[ModuleCode.DIET_LOG.value])
    availability = _availability(unavailable=True)

    with pytest.raises(ModuleUnavailableError) as caught:
        await check(user, availability)

    assert caught.value.status_code == 503
    availability.ensure_available.assert_awaited_once_with((ModuleCode.DIET_LOG,))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_admin_and_disabled_module_will_bypass_availability() -> None:
    """require_module：admin 不受模組停用限制，不查詢停用狀態。"""
    check = require_module(ModuleCode.DIET_LOG)
    availability = _availability(unavailable=True)

    result = await check(_token(admin=True), availability)

    assert result.is_admin
    availability.ensure_available.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_require_module_given_missing_permission_will_raise_access_denied_before_availability() -> None:
    """require_module：未授權者一律 403，不透露模組是否維護中。"""
    check = require_module(ModuleCode.DIET_LOG)
    availability = _availability(unavailable=True)

    with pytest.raises(AccessDeniedError):
        await check(_token(active_modules=[]), availability)

    availability.ensure_available.assert_not_awaited()
