# tests/integration/service/test_system_module_repo_integration.py
"""SystemModuleRepository 預設授權查詢整合測試（真實 AsyncSession）。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.features.user.models import SystemModule
from app.features.user.repositories import SystemModuleRepository
from app.shared.constants import DEFAULT_ACTIVE_MODULES, ModuleCode
from tests.support.integration_database import AsyncSessionFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_get_by_codes_given_module_under_maintenance_will_still_return_it(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """S5：模組維護中（is_active=False）註冊的新使用者仍要拿到該預設模組，重新啟用後才可用。"""
    async with transactional_session_factory() as session:
        module = await session.scalar(select(SystemModule).where(SystemModule.code == ModuleCode.DIET_LOG.value))
        assert module is not None
        module.is_active = False
        await session.flush()

        modules = await SystemModuleRepository(session).get_by_codes(DEFAULT_ACTIVE_MODULES)

        assert ModuleCode.DIET_LOG.value in {m.code for m in modules}
