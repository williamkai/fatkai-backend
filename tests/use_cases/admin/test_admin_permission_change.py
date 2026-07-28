from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import EpochSyncError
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
    session: AsyncMock | None = None,
    admin_service: AsyncMock | None = None,
    permission_epoch_service: AsyncMock | None = None,
) -> AdminPermissionChangeUseCase:
    return AdminPermissionChangeUseCase(
        session=session if session is not None else AsyncMock(spec=AsyncSession),
        admin_service=admin_service if admin_service is not None else AsyncMock(spec=AdminService),
        permission_epoch_service=(
            permission_epoch_service if permission_epoch_service is not None else AsyncMock(spec=PermissionEpochService)
        ),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_user_status_given_new_epoch_will_prepublish_before_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    user = _fake_user_read_admin(is_active=False)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._update_user_status_uncommitted = AsyncMock(return_value=(user, 5))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.update_user_status(1, UserUpdateAdmin.model_validate({"is_active": False}))

    assert result.is_active is False
    epoch_service.prepublish_epoch.assert_awaited_once_with(1, 5)
    epoch_service.repair_epoch.assert_awaited_once_with(1, 5)
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_grant_module_access_given_existing_epoch_will_repair_redis_and_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row()
    admin_service = AsyncMock(spec=AdminService)
    admin_service._grant_module_access_uncommitted = AsyncMock(return_value=(row, 2))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(return_value=None)
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    result = await use_case.grant_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    assert result.module_id == 10
    epoch_service.prepublish_epoch.assert_awaited_once_with(1, 2)
    epoch_service.repair_epoch.assert_awaited_once_with(1, 2)
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_repair_failure_will_raise_after_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._revoke_module_access_uncommitted = AsyncMock(return_value=(row, 3))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(return_value=None)
    epoch_service.repair_epoch = AsyncMock(side_effect=EpochSyncError())
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    with pytest.raises(EpochSyncError):
        await use_case.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    session.commit.assert_awaited_once()
    epoch_service.repair_epoch.assert_awaited_once_with(1, 3)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_revoke_module_access_given_prepublish_failure_will_not_commit() -> None:
    session = AsyncMock(spec=AsyncSession)
    row = _fake_module_access_row(status=ModuleAccessStatus.REVOKED)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._revoke_module_access_uncommitted = AsyncMock(return_value=(row, 3))
    epoch_service = AsyncMock(spec=PermissionEpochService)
    epoch_service.prepublish_epoch = AsyncMock(side_effect=EpochSyncError())
    use_case = _use_case(session=session, admin_service=admin_service, permission_epoch_service=epoch_service)

    with pytest.raises(EpochSyncError):
        await use_case.revoke_module_access(1, ModuleAccessInput(module_code=ModuleCode.DIET_LOG))

    session.commit.assert_not_awaited()
