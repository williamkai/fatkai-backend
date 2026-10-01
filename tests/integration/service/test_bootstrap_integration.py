"""Bootstrap 冪等性整合測試。"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, update

from app.core.bootstrap import _SYSTEM_CATEGORIES, init_system_data, sync_module_availability
from app.database.redis import redis_manager
from app.models import FinanceCategory, SystemModule, User, UserRole
from app.shared.constants import DISABLED_MODULES_KEY, ModuleCode, RoleName
from tests.support.integration_database import AsyncSessionFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _count_system_categories(session_factory: AsyncSessionFactory) -> int:
    async with session_factory() as session:
        result = await session.execute(
            select(func.count())
            .select_from(FinanceCategory)
            .where(
                FinanceCategory.is_system.is_(True),
                FinanceCategory.user_id.is_(None),
                FinanceCategory.parent_id.is_(None),
            )
        )
        return int(result.scalar_one())


async def _run_bootstrap(session_factory: AsyncSessionFactory) -> None:
    async with session_factory() as session:
        await init_system_data(session)


async def test_init_system_data_given_lifespan_baseline_will_keep_system_data_idempotent(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """在 lifespan baseline 上連續執行兩次，系統分類與唯一 admin 均不重複。"""
    baseline_count = await _count_system_categories(transactional_session_factory)

    await _run_bootstrap(transactional_session_factory)
    first_count = await _count_system_categories(transactional_session_factory)
    await _run_bootstrap(transactional_session_factory)
    second_count = await _count_system_categories(transactional_session_factory)

    expected_count = len(_SYSTEM_CATEGORIES)
    assert (baseline_count, first_count, second_count) == (expected_count,) * 3

    async with transactional_session_factory() as session:
        result = await session.execute(
            select(func.count())
            .select_from(User)
            .join(UserRole, User.role_id == UserRole.id)
            .where(UserRole.name == RoleName.ADMIN)
        )
        assert result.scalar_one() == 1


async def test_sync_module_availability_given_disabled_module_in_db_will_rebuild_redis_set(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """啟動同步：Redis 停用集合以 DB 為準重建，殘留的舊 code 會被清掉。"""
    redis = redis_manager.get_client()
    await redis.sadd(DISABLED_MODULES_KEY, ModuleCode.FINANCE.value)

    async with transactional_session_factory() as session:
        await session.execute(
            update(SystemModule).where(SystemModule.code == ModuleCode.NOTE.value).values(is_active=False)
        )
        await sync_module_availability(session, redis)

    assert await redis.smembers(DISABLED_MODULES_KEY) == {ModuleCode.NOTE.value}


async def test_bootstrap_given_admin_disabled_and_renamed_module_will_keep_admin_settings_and_resync_redis(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-120：Admin 維護過的 Module 名稱／is_active，經 startup 同順序重跑後不被 bootstrap 覆寫。"""
    redis = redis_manager.get_client()
    async with transactional_session_factory() as session:
        await session.execute(
            update(SystemModule)
            .where(SystemModule.code == ModuleCode.NOTE.value)
            .values(name="Admin 改名", is_active=False)
        )
        await session.commit()

    async with transactional_session_factory() as session:
        await init_system_data(session)
    async with transactional_session_factory() as session:
        await sync_module_availability(session, redis)

    async with transactional_session_factory() as session:
        module = (
            await session.execute(select(SystemModule).where(SystemModule.code == ModuleCode.NOTE.value))
        ).scalar_one()
        assert (module.name, module.is_active) == ("Admin 改名", False)
    assert await redis.smembers(DISABLED_MODULES_KEY) == {ModuleCode.NOTE.value}
