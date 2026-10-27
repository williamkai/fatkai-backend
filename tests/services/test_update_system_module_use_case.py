# tests/services/test_update_system_module_use_case.py
"""UpdateSystemModuleUseCase 單元測試：DB commit 與 Redis 停用集合的 fail-closed 順序。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import RedisUnavailableError
from app.features.user.schemas.admin_schema import SystemModuleRead, SystemModuleUpdate
from app.features.user.services.admin_service import AdminService
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.features.user.use_cases import UpdateSystemModuleUseCase
from app.shared.constants import ModuleCode


def _module_read(*, is_active: bool) -> SystemModuleRead:
    return SystemModuleRead(
        id=10,
        code=ModuleCode.NOTE.value,
        name="筆記",
        description=None,
        is_active=is_active,
    )


def _use_case(*, is_active: bool) -> tuple[UpdateSystemModuleUseCase, MagicMock]:
    """回傳 use case 與記錄呼叫順序的 manager（session.commit／availability.set_disabled）。"""
    # 僅用於 attach_mock 記錄跨物件呼叫順序的 parent mock，無對應 spec 類別
    manager = MagicMock()
    session = AsyncMock(spec=AsyncSession)
    admin_service = AsyncMock(spec=AdminService)
    admin_service._update_module_uncommitted = AsyncMock(return_value=_module_read(is_active=is_active))
    availability = AsyncMock(spec=ModuleAvailabilityService)
    manager.attach_mock(session.commit, "commit")
    manager.attach_mock(availability.set_disabled, "set_disabled")
    return UpdateSystemModuleUseCase(session, admin_service, availability), manager


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_disable_will_publish_disabled_before_commit() -> None:
    """停用：先寫 Redis 停用集合再 commit，Redis 失敗不會留下「DB 停用但仍可用」（fail-closed）。"""
    use_case, manager = _use_case(is_active=False)

    result = await use_case.execute(10, SystemModuleUpdate(is_active=False))

    assert result.is_active is False
    assert [c[0] for c in manager.mock_calls] == ["set_disabled", "commit"]
    assert manager.mock_calls[0].args == (ModuleCode.NOTE.value,)
    assert manager.mock_calls[0].kwargs == {"disabled": True}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_enable_will_remove_disabled_after_commit() -> None:
    """啟用：commit 成功後才從停用集合移除，commit 失敗時模組維持停用。"""
    use_case, manager = _use_case(is_active=True)

    await use_case.execute(10, SystemModuleUpdate(is_active=True))

    assert [c[0] for c in manager.mock_calls] == ["commit", "set_disabled"]
    assert manager.mock_calls[1].kwargs == {"disabled": False}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_redis_failure_on_disable_will_not_commit() -> None:
    """停用時 Redis 寫入失敗：不 commit，錯誤往外拋（503），Admin 可重試。"""
    use_case, manager = _use_case(is_active=False)
    manager.set_disabled.side_effect = RedisUnavailableError()

    with pytest.raises(RedisUnavailableError):
        await use_case.execute(10, SystemModuleUpdate(is_active=False))

    assert [c[0] for c in manager.mock_calls] == ["set_disabled"]
