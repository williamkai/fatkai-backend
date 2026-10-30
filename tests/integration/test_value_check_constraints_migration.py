"""finance／nutrition 數值 CHECK 約束 migration 的升降級、違規資料中止與修復重跑。"""

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.features.nutrition.models import FoodItem
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import build_food_item

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "deploy/migrations/versions/2026_10_30_1200-c9a5e1b7f3d6_add_value_check_constraints.py"
)


async def _run_migration(session: AsyncSession, direction: Literal["upgrade", "downgrade"]) -> None:
    spec = importlib.util.spec_from_file_location("value_check_constraints_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    migration_step: Callable[[], None] = getattr(module, direction)

    def run(sync_session: Session) -> None:
        with Operations.context(MigrationContext.configure(sync_session.connection())):
            migration_step()

    await session.run_sync(run)


async def _check_names(session: AsyncSession, table: str) -> set[str]:
    def read(sync_session: Session) -> set[str]:
        checks = inspect(sync_session.connection()).get_check_constraints(table)
        return {check["name"] for check in checks if check["name"] is not None}

    return await session.run_sync(read)


async def test_migration_roundtrip_will_drop_and_restore_check_constraints(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        for _ in range(2):
            await _run_migration(session, "downgrade")
            assert "ck_diet_log_meal_type" not in await _check_names(session, "diet_logs")
            assert "ck_finance_goal_target_amount_positive" not in await _check_names(session, "finance_goals")

            await _run_migration(session, "upgrade")
            assert "ck_diet_log_meal_type" in await _check_names(session, "diet_logs")
            assert "ck_finance_goal_target_amount_positive" in await _check_names(session, "finance_goals")
            assert "ck_food_item_sodium_non_negative" in await _check_names(session, "food_items")


async def test_upgrade_given_violating_rows_will_abort_listing_table_and_id_then_pass_after_repair(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        await _run_migration(session, "downgrade")
        food = build_food_item(name="違規食物")
        session.add(food)
        await session.flush()
        await session.execute(update(FoodItem).where(FoodItem.id == food.id).values(calories=-1))

        with pytest.raises(RuntimeError, match=rf"food_items.*ck_food_item_calories_non_negative.*{food.id}"):
            await _run_migration(session, "upgrade")
        assert "ck_food_item_calories_non_negative" not in await _check_names(session, "food_items")

        await session.execute(update(FoodItem).where(FoodItem.id == food.id).values(calories=0))
        await _run_migration(session, "upgrade")
        assert "ck_food_item_calories_non_negative" in await _check_names(session, "food_items")
