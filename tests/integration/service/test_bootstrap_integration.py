"""Bootstrap 冪等性整合測試。"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.bootstrap import _SYSTEM_CATEGORIES, init_system_data
from app.models import FinanceCategory, User, UserRole
from app.shared.constants import RoleName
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
