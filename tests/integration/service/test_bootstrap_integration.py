"""Bootstrap 冪等性整合測試。"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select

from app.core.bootstrap import _SYSTEM_CATEGORIES, init_system_data
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import FinanceCategory


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _drop_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _count_system_categories() -> int:
    async with AsyncSessionLocal() as session:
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


@pytest.mark.integration
def test_init_system_data_finance_categories_idempotent() -> None:
    """連續執行 bootstrap 兩次，系統分類數量應維持不變。"""

    async def _run() -> None:
        await _drop_schema()
        await _create_schema()
        try:
            async with AsyncSessionLocal() as session:
                await init_system_data(session)
            first_count = await _count_system_categories()
            assert first_count == len(_SYSTEM_CATEGORIES)

            async with AsyncSessionLocal() as session:
                await init_system_data(session)
            second_count = await _count_system_categories()
            assert second_count == len(_SYSTEM_CATEGORIES)
        finally:
            await _drop_schema()

    asyncio.run(_run())
