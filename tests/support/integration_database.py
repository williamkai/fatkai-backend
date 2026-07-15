import asyncio
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from tests.support.integration_resources import IntegrationTestInfrastructureError

type AsyncSessionFactory = async_sessionmaker[AsyncSession]
type DBDependencyOverride = Callable[[], AsyncGenerator[AsyncSession]]

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _upgrade_schema_to_head() -> None:
    config = Config(str(_PROJECT_ROOT / "deploy" / "alembic.ini"))
    config.set_main_option("script_location", str(_PROJECT_ROOT / "deploy" / "migrations"))
    command.upgrade(config, "head")
    command.current(config, check_heads=True)


async def _run_schema_upgrade() -> None:
    worker = asyncio.create_task(asyncio.to_thread(_upgrade_schema_to_head))
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError as cancellation:
        try:
            await worker
        except Exception as worker_error:
            raise cancellation from worker_error
        raise


async def reset_and_migrate_test_schema(connection: AsyncConnection) -> None:
    """重建專用 public schema，並以正式 Alembic 路徑升級至 head。"""
    try:
        await connection.execute(DropSchema("public", if_exists=True, cascade=True))
        await connection.execute(CreateSchema("public"))
        await connection.commit()
        await _run_schema_upgrade()
    except Exception as e:
        try:
            await connection.rollback()
        except Exception as rollback_error:
            failures = ExceptionGroup("schema setup 與 connection rollback 均失敗", [e, rollback_error])
            raise IntegrationTestInfrastructureError("無法重建測試 schema，且 connection rollback 失敗") from failures
        raise IntegrationTestInfrastructureError("無法重建並遷移 integration 測試 schema") from e


def create_transactional_session_factory(connection: AsyncConnection) -> AsyncSessionFactory:
    """建立每個 request 都可產生新 Session 的 savepoint factory。"""
    return async_sessionmaker(
        bind=connection,
        class_=AsyncSession,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


def create_db_dependency_override(session_factory: AsyncSessionFactory) -> DBDependencyOverride:
    """保留 production get_db 的 commit／rollback 語意。"""

    async def _override() -> AsyncGenerator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
                if session.in_transaction():
                    await session.commit()
            except Exception:
                await session.rollback()
                raise

    return _override
