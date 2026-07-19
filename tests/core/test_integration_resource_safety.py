import asyncio
from threading import Event
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.support import integration_database
from tests.support.integration_database import reset_and_migrate_test_schema
from tests.support.integration_resources import (
    IntegrationTestInfrastructureError,
    TestResourceIdentity,
    UnsafeTestResourceError,
    build_advisory_lock_key,
    hold_advisory_lock,
    validate_connected_database,
    validate_test_resource_identity,
    validate_transactional_fixture_marker,
)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reset_schema_given_drop_failure_will_rollback_connection() -> None:
    connection_mock = AsyncMock(spec=AsyncConnection)
    connection_mock.execute.side_effect = RuntimeError("drop failed")
    connection = cast(AsyncConnection, connection_mock)

    with pytest.raises(IntegrationTestInfrastructureError, match="無法重建"):
        await reset_and_migrate_test_schema(connection)

    connection_mock.rollback.assert_awaited_once_with()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reset_schema_given_cancelled_migration_will_wait_for_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = Event()
    release = Event()
    finished = Event()

    def blocking_upgrade() -> None:
        started.set()
        release.wait()
        finished.set()

    monkeypatch.setattr(integration_database, "_upgrade_schema_to_head", blocking_upgrade)
    connection = cast(AsyncConnection, AsyncMock(spec=AsyncConnection))
    task = asyncio.create_task(reset_and_migrate_test_schema(connection))
    await _wait_until_set(started)

    task.cancel()
    await asyncio.sleep(0)
    try:
        assert not task.done()
    finally:
        release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_advisory_lock_given_acquire_query_failure_will_raise_typed_error() -> None:
    connection_mock = AsyncMock(spec=AsyncConnection)
    connection_mock.scalar.side_effect = RuntimeError("acquire failed")
    connection = cast(AsyncConnection, connection_mock)

    with pytest.raises(IntegrationTestInfrastructureError, match="取得.*鎖"):
        async with hold_advisory_lock(connection, lock_key=123):
            pytest.fail("不應進入 advisory lock body")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_advisory_lock_given_body_and_unlock_failures_will_preserve_both_errors() -> None:
    connection_mock = AsyncMock(spec=AsyncConnection)
    connection_mock.scalar.side_effect = [True, RuntimeError("unlock failed")]
    connection = cast(AsyncConnection, connection_mock)

    with pytest.raises(IntegrationTestInfrastructureError, match="測試執行失敗") as exc_info:
        async with hold_advisory_lock(connection, lock_key=123):
            raise ValueError("body failed")

    cause = exc_info.value.__cause__
    assert isinstance(cause, BaseExceptionGroup)
    assert any(isinstance(error, ValueError) for error in cause.exceptions)
    assert any(isinstance(error, IntegrationTestInfrastructureError) for error in cause.exceptions)


@pytest.mark.unit
def test_validate_resources_given_non_test_database_will_reject() -> None:
    identity = TestResourceIdentity(
        mode="testing",
        postgres_host="127.0.0.1",
        postgres_port=5435,
        postgres_database="fatkai_api_db",
        redis_host="127.0.0.1",
        redis_port=6381,
        redis_database=0,
    )

    with pytest.raises(UnsafeTestResourceError, match="PostgreSQL"):
        validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_resources_given_non_testing_mode_will_reject() -> None:
    identity = _safe_identity(mode="development")

    with pytest.raises(UnsafeTestResourceError, match="mode"):
        validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_resources_given_company_test_identity_will_pass() -> None:
    validate_test_resource_identity(_safe_identity())


@pytest.mark.unit
def test_validate_resources_given_home_test_identity_will_pass() -> None:
    identity = TestResourceIdentity(
        mode="testing",
        postgres_host="localhost",
        postgres_port=5432,
        postgres_database="testdb",
        redis_host="localhost",
        redis_port=6380,
        redis_database=0,
    )

    validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_resources_given_non_test_redis_will_reject() -> None:
    identity = _safe_identity(redis_port=6379)

    with pytest.raises(UnsafeTestResourceError, match="redis_port"):
        validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_resources_given_remote_postgres_host_will_reject() -> None:
    identity = _safe_identity(postgres_host="database.internal")

    with pytest.raises(UnsafeTestResourceError, match="postgres_host"):
        validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_resources_given_remote_redis_host_will_reject() -> None:
    identity = _safe_identity(redis_host="redis.internal")

    with pytest.raises(UnsafeTestResourceError, match="redis_host"):
        validate_test_resource_identity(identity)


@pytest.mark.unit
def test_validate_connected_database_given_mismatch_will_reject() -> None:
    with pytest.raises(UnsafeTestResourceError, match="actual=fatkai_api_db"):
        validate_connected_database(
            configured_database="global_test_db",
            actual_database="fatkai_api_db",
        )


@pytest.mark.unit
def test_build_lock_key_given_same_database_will_return_stable_value() -> None:
    first = build_advisory_lock_key("global_test_db")
    second = build_advisory_lock_key("global_test_db")

    assert first == second
    assert first != build_advisory_lock_key("another_test_db")


@pytest.mark.unit
def test_transactional_fixture_given_missing_marker_will_reject_before_schema_reset() -> None:
    with pytest.raises(IntegrationTestInfrastructureError, match="缺少 @pytest.mark.transactional"):
        validate_transactional_fixture_marker(
            node_id="tests/integration/api/test_example.py::test_example",
            fixture_names=("async_client", "transactional_app"),
            has_transactional_marker=False,
        )


@pytest.mark.unit
def test_transactional_fixture_given_marker_will_pass() -> None:
    validate_transactional_fixture_marker(
        node_id="tests/integration/api/test_example.py::test_example",
        fixture_names=("async_client", "transactional_app"),
        has_transactional_marker=True,
    )


def _safe_identity(
    *,
    mode: str = "testing",
    postgres_host: str = "127.0.0.1",
    redis_host: str = "127.0.0.1",
    redis_port: int = 6381,
) -> TestResourceIdentity:
    return TestResourceIdentity(
        mode=mode,
        postgres_host=postgres_host,
        postgres_port=5435,
        postgres_database="global_test_db",
        redis_host=redis_host,
        redis_port=redis_port,
        redis_database=0,
    )


async def _wait_until_set(event: Event) -> None:
    for _ in range(100):
        if event.is_set():
            return
        await asyncio.sleep(0.01)
    pytest.fail("背景 migration worker 未啟動")
