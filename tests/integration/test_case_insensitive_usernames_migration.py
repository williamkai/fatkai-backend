"""username functional unique index 的升降級、碰撞中止與修復重跑。"""

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.features.user.models import User
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "deploy/migrations/versions/2026_10_30_1100-b8f4d0a6e2c5_case_insensitive_usernames.py"
)


async def _run_migration(session: AsyncSession, direction: Literal["upgrade", "downgrade"]) -> None:
    spec = importlib.util.spec_from_file_location("case_insensitive_usernames_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    migration_step: Callable[[], None] = getattr(module, direction)

    def run(sync_session: Session) -> None:
        with Operations.context(MigrationContext.configure(sync_session.connection())):
            migration_step()

    await session.run_sync(run)


async def _unique_index_names(session: AsyncSession) -> set[str]:
    def read(sync_session: Session) -> set[str]:
        return {
            index["name"]
            for index in inspect(sync_session.connection()).get_indexes("users")
            if index["unique"] and index["name"] is not None
        }

    return await session.run_sync(read)


async def test_migration_roundtrip_given_mixed_case_username_will_preserve_case_and_restore_indexes(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await session.execute(update(User).where(User.id == credentials.user_id).values(username="KaiCase"))
        for _ in range(2):
            await _run_migration(session, "downgrade")
            indexes = await _unique_index_names(session)
            assert "ix_users_username" in indexes
            assert "uq_users_username_lower" not in indexes

            await _run_migration(session, "upgrade")
            indexes = await _unique_index_names(session)
            assert "uq_users_username_lower" in indexes
            assert "ix_users_username" not in indexes
            assert await session.scalar(select(User.username).where(User.id == credentials.user_id)) == "KaiCase"


async def test_upgrade_given_case_collisions_will_abort_before_ddl_and_allow_retry_after_repair(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    first = await api_user_factory.create()
    second = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _run_migration(session, "downgrade")
        await session.execute(update(User).where(User.id == first.user_id).values(username="KaiCase"))
        await session.execute(update(User).where(User.id == second.user_id).values(username="kaicase"))

        with pytest.raises(RuntimeError, match="users.username.*人工處理.*kaicase"):
            await _run_migration(session, "upgrade")

        assert "ix_users_username" in await _unique_index_names(session)
        assert "uq_users_username_lower" not in await _unique_index_names(session)
        assert await session.scalar(select(User.username).where(User.id == first.user_id)) == "KaiCase"
        assert await session.scalar(select(User.username).where(User.id == second.user_id)) == "kaicase"
        await session.execute(update(User).where(User.id == second.user_id).values(username="OtherCase"))
        await _run_migration(session, "upgrade")
        assert "uq_users_username_lower" in await _unique_index_names(session)


async def test_upgrade_given_multiple_null_usernames_will_preserve_social_login_users(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    first = await api_user_factory.create()
    second = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _run_migration(session, "downgrade")
        ids = [first.user_id, second.user_id]
        await session.execute(update(User).where(User.id.in_(ids)).values(username=None))

        await _run_migration(session, "upgrade")

        usernames = (await session.scalars(select(User.username).where(User.id.in_(ids)))).all()
        assert usernames == [None, None]
