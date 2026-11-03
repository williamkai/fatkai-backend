# tests/integration/conftest.py
from __future__ import annotations

from collections.abc import AsyncIterator, Collection
from typing import cast

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.factory import create_app
from app.database.postgres import engine, get_db
from app.database.redis import redis_manager
from tests.support.integration_database import (
    AsyncSessionFactory,
    create_db_dependency_override,
    create_transactional_session_factory,
    reset_and_migrate_test_schema,
)
from tests.support.integration_resources import (
    build_advisory_lock_key,
    fetch_current_database,
    hold_advisory_lock,
    resource_identity_from_settings,
    validate_connected_database,
    validate_test_resource_identity,
    validate_transactional_fixture_marker,
)
from tests.utility.factory import (
    ApiUserFactory,
    BodyMetricFactory,
    CartFactory,
    ChatFactory,
    DateInviteFactory,
    FoodCatalogFactory,
    LegacyRoleFactory,
    MealSessionFactory,
    MealSessionItemFactory,
    NoteFactory,
)


@pytest.fixture(autouse=True)
def require_integration_mode() -> None:
    """所有 integration tests 的 MODE gate；資源身分另由 session guard 驗證。"""
    if settings.MODE != "testing":
        pytest.skip("integration test 僅在 testing MODE 下執行，避免誤刪非測試資料庫。")


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def integration_control() -> AsyncIterator[AsyncConnection]:
    """驗證並鎖定所有 integration tests 共用的專用 PostgreSQL。"""
    identity = resource_identity_from_settings(settings)
    validate_test_resource_identity(identity)
    control_engine = create_async_engine(settings.DATABASE.postgres.url, poolclass=NullPool)
    try:
        async with control_engine.connect() as connection:
            actual_database = await fetch_current_database(connection)
            validate_connected_database(
                configured_database=identity.postgres_database,
                actual_database=actual_database,
            )
            lock_key = build_advisory_lock_key(actual_database)
            async with hold_advisory_lock(connection, lock_key=lock_key):
                yield connection
    finally:
        await control_engine.dispose()


def _validate_transactional_test_markers(request: pytest.FixtureRequest) -> None:
    for item in request.session.items:
        fixture_names = cast(Collection[str], getattr(item, "fixturenames", ()))
        validate_transactional_fixture_marker(
            node_id=item.nodeid,
            fixture_names=fixture_names,
            has_transactional_marker=item.get_closest_marker("transactional") is not None,
        )


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def transactional_app(
    integration_control: AsyncConnection,
    request: pytest.FixtureRequest,
) -> AsyncIterator[FastAPI]:
    _validate_transactional_test_markers(request)
    await reset_and_migrate_test_schema(integration_control)
    app = create_app()
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture(loop_scope="session")
async def transactional_session_factory(transactional_app: FastAPI) -> AsyncIterator[AsyncSessionFactory]:
    async with engine.connect() as connection:
        outer_transaction = await connection.begin()
        session_factory = create_transactional_session_factory(connection)
        try:
            yield session_factory
        finally:
            if outer_transaction.is_active:
                await outer_transaction.rollback()


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def clean_transactional_redis(transactional_app: FastAPI) -> AsyncIterator[None]:
    """每個 integration 案例前後清空已通過安全門的專用 Redis。"""
    async with redis_manager.get_client() as client:
        await client.flushdb()
    try:
        yield
    finally:
        async with redis_manager.get_client() as client:
            await client.flushdb()


@pytest_asyncio.fixture
async def api_user_factory(transactional_session_factory: AsyncSessionFactory) -> ApiUserFactory:
    return ApiUserFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def note_factory(transactional_session_factory: AsyncSessionFactory) -> NoteFactory:
    return NoteFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def food_catalog_factory(transactional_session_factory: AsyncSessionFactory) -> FoodCatalogFactory:
    return FoodCatalogFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def chat_factory(transactional_session_factory: AsyncSessionFactory) -> ChatFactory:
    return ChatFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def date_invite_factory(transactional_session_factory: AsyncSessionFactory) -> DateInviteFactory:
    return DateInviteFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def meal_session_factory(transactional_session_factory: AsyncSessionFactory) -> MealSessionFactory:
    return MealSessionFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def meal_session_item_factory(transactional_session_factory: AsyncSessionFactory) -> MealSessionItemFactory:
    return MealSessionItemFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def cart_factory(transactional_session_factory: AsyncSessionFactory) -> CartFactory:
    return CartFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def legacy_role_factory(transactional_session_factory: AsyncSessionFactory) -> LegacyRoleFactory:
    return LegacyRoleFactory(transactional_session_factory)


@pytest_asyncio.fixture
async def body_metric_factory(transactional_session_factory: AsyncSessionFactory) -> BodyMetricFactory:
    return BodyMetricFactory(transactional_session_factory)


@pytest_asyncio.fixture(loop_scope="session")
async def async_client(
    transactional_app: FastAPI,
    transactional_session_factory: AsyncSessionFactory,
) -> AsyncIterator[AsyncClient]:
    previous_override = transactional_app.dependency_overrides.get(get_db)
    transactional_app.dependency_overrides[get_db] = create_db_dependency_override(transactional_session_factory)
    transport = ASGITransport(app=transactional_app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
    finally:
        if previous_override is None:
            transactional_app.dependency_overrides.pop(get_db, None)
        else:
            transactional_app.dependency_overrides[get_db] = previous_override
