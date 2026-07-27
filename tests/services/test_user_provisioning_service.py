# tests/services/test_user_provisioning_service.py
"""UserProvisioningService 單元測試。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.auth.services.user_provisioning_service import UserProvisioningService
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.models import User as _User  # noqa: F401  # 觸發ORM mapper完整註冊
from app.shared.constants import ModuleAccessStatus


def _svc(
    *,
    role_repo: AsyncMock,
    user_repo: AsyncMock,
    system_module_repo: AsyncMock,
    user_module_access_repo: AsyncMock,
    social_repo: AsyncMock | None = None,
) -> UserProvisioningService:
    session = AsyncMock(spec=AsyncSession)
    return UserProvisioningService(
        session,
        user_repo,
        role_repo,
        system_module_repo,
        user_module_access_repo,
        social_repo or AsyncMock(spec=UserSocialAccountRepository),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_provision_new_user_will_batch_create_module_access_in_one_call() -> None:
    """M-SP2-B06-01：預設Module grant必須是單次批次寫入，不可逐筆呼叫create()（query-in-loop）。"""
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=SimpleNamespace(id=42))
    modules = [SimpleNamespace(id=10), SimpleNamespace(id=11), SimpleNamespace(id=12)]
    system_module_repo = AsyncMock(spec=SystemModuleRepository)
    system_module_repo.get_active_by_codes = AsyncMock(return_value=modules)
    user_module_access_repo = AsyncMock(spec=UserModuleAccessRepository)

    svc = _svc(
        role_repo=role_repo,
        user_repo=user_repo,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
    )

    await svc.provision_new_user_uncommitted(user_data={"email": "a@example.com", "username": "a"})

    user_module_access_repo.create_many.assert_awaited_once_with(
        [
            {"user_id": 42, "module_id": 10, "status": ModuleAccessStatus.ACTIVE},
            {"user_id": 42, "module_id": 11, "status": ModuleAccessStatus.ACTIVE},
            {"user_id": 42, "module_id": 12, "status": ModuleAccessStatus.ACTIVE},
        ]
    )
    user_module_access_repo.create.assert_not_called()
