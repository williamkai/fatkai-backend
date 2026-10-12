from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import func, inspect, select
from sqlalchemy.engine import Connection

from app.core.config import settings
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.database.redis import redis_manager
from app.features.user.models import SystemModule, User, UserModuleAccess
from app.shared.constants import ModuleAccessStatus, ModuleCode
from tests.support.integration_database import AsyncSessionFactory, create_transactional_session_factory
from tests.support.integration_resources import build_advisory_lock_key
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def rollback_audit_usernames(transactional_app: FastAPI) -> AsyncIterator[list[str]]:
    usernames: list[str] = []
    yield usernames
    if not usernames:
        return
    async with AsyncSessionLocal() as independent_session:
        persisted = set(
            (await independent_session.scalars(select(User.username).where(User.username.in_(usernames)))).all()
        )
    assert persisted == set()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def redis_cleanup_audit(transactional_app: FastAPI) -> AsyncIterator[list[str]]:
    keys: list[str] = []
    yield keys
    if not keys:
        return
    async with redis_manager.get_client() as client:
        values = await client.mget(keys)
    remaining = [key for key, value in zip(keys, values, strict=True) if value is not None]
    assert remaining == []


async def test_commit_given_outer_transaction_will_not_be_visible_to_independent_connection(
    api_user_factory: ApiUserFactory,
    rollback_audit_usernames: list[str],
) -> None:
    credentials = await api_user_factory.create()
    rollback_audit_usernames.append(credentials.username)

    async with AsyncSessionLocal() as independent_session:
        persisted_user_id = await independent_session.scalar(select(User.id).where(User.id == credentials.user_id))

    assert persisted_user_id is None


async def test_api_user_factory_given_explicit_module_statuses_will_persist_domain_arrange_data(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create(
        module_accesses={
            ModuleCode.BODY_METRIC: ModuleAccessStatus.PENDING,
            ModuleCode.WORKOUT_LOG: ModuleAccessStatus.REJECTED,
        }
    )

    async with transactional_session_factory() as session:
        rows = (
            await session.execute(
                select(SystemModule.code, UserModuleAccess.status)
                .join(UserModuleAccess, UserModuleAccess.module_id == SystemModule.id)
                .where(UserModuleAccess.user_id == credentials.user_id)
            )
        ).all()

    assert {ModuleCode(code): ModuleAccessStatus(status) for code, status in rows} == {
        ModuleCode.BODY_METRIC: ModuleAccessStatus.PENDING,
        ModuleCode.WORKOUT_LOG: ModuleAccessStatus.REJECTED,
    }


async def test_redis_cleanup_given_transactional_test_without_async_client_will_remove_sentinel(
    redis_cleanup_audit: list[str],
) -> None:
    key = "test:harness:redis-cleanup-sentinel"
    redis_cleanup_audit.append(key)

    async with redis_manager.get_client() as client:
        await client.set(key, "dirty")
        assert await client.get(key) == "dirty"


async def test_lock_given_transactional_session_will_reject_second_connection(
    transactional_app: FastAPI,
) -> None:
    lock_key = build_advisory_lock_key(settings.DATABASE.postgres.db_name)

    async with engine.connect() as independent_connection:
        acquired = await independent_connection.scalar(select(func.pg_try_advisory_lock(lock_key)))

    assert acquired is False


async def test_migration_given_empty_schema_will_create_all_metadata_tables(
    transactional_app: FastAPI,
) -> None:
    async with engine.connect() as connection:
        table_names = await connection.run_sync(_get_table_names)

    assert "alembic_version" in table_names
    assert set(Base.metadata.tables).issubset(table_names)


def _get_table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


async def test_commit_given_outer_transaction_rolled_back_will_remove_probe_without_test_order_dependency(
    transactional_app: FastAPI,
) -> None:
    """單一案例覆蓋 savepoint commit 與 outer rollback，單跑也必須完成驗證。"""
    async with engine.connect() as connection:
        outer_transaction = await connection.begin()
        try:
            factory = ApiUserFactory(create_transactional_session_factory(connection))
            credentials = await factory.create()
            assert await connection.scalar(select(User.id).where(User.id == credentials.user_id)) == credentials.user_id
        finally:
            await outer_transaction.rollback()

    async with AsyncSessionLocal() as independent_session:
        leaked = await independent_session.scalar(select(User.id).where(User.username == credentials.username))
    assert leaked is None
