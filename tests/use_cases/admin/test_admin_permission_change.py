# tests/use_cases/admin/test_admin_permission_change.py
"""AdminPermissionChangeUseCase 單元測試（驗證 Redis epoch 同步協調）。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.schemas.admin_schema import ModuleAccessInput, UserUpdateAdmin
from app.features.user.services.admin_service import AdminService
from app.shared.constants import ModuleAccessStatus, ModuleCode
from app.use_cases.admin import AdminPermissionChangeUseCase

_FIXED_DT = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def _fake_user_read_admin(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "id": 1,
        "user_uuid": "550e8400-e29b-41d4-a716-446655440000",
        "username": "admin_user",
        "email": "admin_user@example.com",
        "is_active": True,
        "created_at": _FIXED_DT,
        "role_id": 2,
        "role_name": "user",
        "profile": None,
        "module_access": [],
    }
    return SimpleNamespace(**{**base, **overrides})


def _fake_module_access_row(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "id": 100,
        "user_id": 1,
        "module_id": 10,
        "status": ModuleAccessStatus.ACTIVE,
        "admin_note": None,
        "created_at": _FIXED_DT,
        "updated_at": _FIXED_DT,
        "module_code": ModuleCode.DIET_LOG.value,
        "module_name": "飲食",
        "username": "u1",
        "email": "u1@example.com",
    }
    return SimpleNamespace(**{**base, **overrides})


def _use_case(
    *,
    admin_service: AsyncMock | None = None,
    permission_epoch_service: AsyncMock | None = None,
) -> AdminPermissionChangeUseCase:
    epoch_svc = (
        permission_epoch_service if permission_epoch_service is not None else AsyncMock(spec=PermissionEpochService)
    )
    if not isinstance(epoch_svc.set_redis_epoch, AsyncMock):
        epoch_svc.set_redis_epoch = AsyncMock(return_value=None)
    return AdminPermissionChangeUseCase(
        admin_service=admin_service if admin_service is not None else AsyncMock(spec=AdminService),
        permission_epoch_service=epoch_svc,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_given_new_epoch_will_sync_redis() -> None:
    """update_user_status：AdminService 回傳 new_epoch 時應寫入 Redis。"""
    user = _fake_user_read_admin(is_active=False)
    admin_svc = AsyncMock(spec=AdminService)
    admin_svc.update_user_status = AsyncMock(return_value=(user, 5))
    epoch_svc = AsyncMock(spec=PermissionEpochService)
    epoch_svc.set_redis_epoch = AsyncMock(return_value=None)

    uc = _use_case(admin_service=admin_svc, permission_epoch_service=epoch_svc)
    out = await uc.update_user_status(
        1,
        UserUpdateAdmin.model_validate({"is_active": False}),
    )

    assert out.is_active is False
    epoch_svc.set_redis_epoch.assert_awaited_once_with(1, 5)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_given_no_epoch_will_skip_redis() -> None:
    """update_user_status：無 epoch bump 時不應呼叫 set_redis_epoch。"""
    user = _fake_user_read_admin()
    admin_svc = AsyncMock(spec=AdminService)
    admin_svc.update_user_status = AsyncMock(return_value=(user, None))
    epoch_svc = AsyncMock(spec=PermissionEpochService)
    epoch_svc.set_redis_epoch = AsyncMock(return_value=None)

    uc = _use_case(admin_service=admin_svc, permission_epoch_service=epoch_svc)
    await uc.update_user_status(1, UserUpdateAdmin.model_validate({}))

    epoch_svc.set_redis_epoch.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_given_new_epoch_will_sync_redis() -> None:
    """grant_module_access：成功授權且 bump epoch 時應寫入 Redis。"""
    row = _fake_module_access_row()
    admin_svc = AsyncMock(spec=AdminService)
    admin_svc.grant_module_access = AsyncMock(return_value=(row, 2))
    epoch_svc = AsyncMock(spec=PermissionEpochService)
    epoch_svc.set_redis_epoch = AsyncMock(return_value=None)

    uc = _use_case(admin_service=admin_svc, permission_epoch_service=epoch_svc)
    out = await uc.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    assert out.module_id == 10
    epoch_svc.set_redis_epoch.assert_awaited_once_with(1, 2)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_given_no_epoch_will_skip_redis() -> None:
    """grant_module_access：已是 ACTIVE 時不 bump，不應寫入 Redis。"""
    row = _fake_module_access_row()
    admin_svc = AsyncMock(spec=AdminService)
    admin_svc.grant_module_access = AsyncMock(return_value=(row, None))
    epoch_svc = AsyncMock(spec=PermissionEpochService)
    epoch_svc.set_redis_epoch = AsyncMock(return_value=None)

    uc = _use_case(admin_service=admin_svc, permission_epoch_service=epoch_svc)
    await uc.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    epoch_svc.set_redis_epoch.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_new_epoch_will_sync_redis() -> None:
    """revoke_module_access：成功撤銷且 bump epoch 時應寫入 Redis。"""
    row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    admin_svc = AsyncMock(spec=AdminService)
    admin_svc.revoke_module_access = AsyncMock(return_value=(row, 3))
    epoch_svc = AsyncMock(spec=PermissionEpochService)
    epoch_svc.set_redis_epoch = AsyncMock(return_value=None)

    uc = _use_case(admin_service=admin_svc, permission_epoch_service=epoch_svc)
    out = await uc.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    assert out.status == ModuleAccessStatus.REVOKED
    epoch_svc.set_redis_epoch.assert_awaited_once_with(1, 3)
