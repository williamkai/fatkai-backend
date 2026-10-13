"""users.email 轉小寫 migration 整合測試（S6）：直接對測試 DB 執行 migration 的 upgrade()。"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Literal

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text, update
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
    / "deploy/migrations/versions/2026_10_01_1200-c3f8a2d6e911_lowercase_user_emails.py"
)


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lowercase_user_emails_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _drop_email_lowercase_check(session: AsyncSession) -> None:
    """此檔測的是早於 ck_users_email_lowercase 的歷史資料 migration，需要能寫入大小寫混用的列。
    DDL 在測試的外層交易內執行，測試結束會隨交易一起回滾，不影響其他測試。"""
    await session.execute(text("ALTER TABLE users DROP CONSTRAINT ck_users_email_lowercase"))


async def _run_upgrade(session: AsyncSession) -> None:
    await _run_migration(session, "upgrade")


async def _run_migration(session: AsyncSession, direction: Literal["upgrade", "downgrade"]) -> None:
    module = _load_migration()
    migration_step: Callable[[], None] = getattr(module, direction)

    def run(sync_session: Session) -> None:
        connection = sync_session.connection()
        with Operations.context(MigrationContext.configure(connection)):
            migration_step()

    await session.run_sync(run)


@pytest.mark.parametrize("email", ["Rollback.Mixed@Example.com", "rollback.lower@example.com"])
async def test_downgrade_given_normalized_email_will_preserve_compatible_data_without_restoring_case(
    email: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-129：此資料 migration 的 downgrade 為 no-op，原始大小寫不可逆且不應捏造還原。"""
    credentials = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _drop_email_lowercase_check(session)
        await session.execute(update(User).where(User.id == credentials.user_id).values(email=email))
        before_username = await session.scalar(select(User.username).where(User.id == credentials.user_id))
        await _run_migration(session, "upgrade")
        await _run_migration(session, "downgrade")
        row = (await session.execute(select(User.email, User.username).where(User.id == credentials.user_id))).one()
        assert row.email == email.lower()
        assert row.username == before_username
        await _run_migration(session, "upgrade")
        assert await session.scalar(select(User.email).where(User.id == credentials.user_id)) == email.lower()


async def test_upgrade_given_mixed_case_email_will_lowercase_it(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        await _drop_email_lowercase_check(session)
        await session.execute(
            update(User).where(User.id == credentials.user_id).values(email="Legacy.Mixed@Example.com")
        )

        await _run_upgrade(session)

        email = await session.scalar(select(User.email).where(User.id == credentials.user_id))
        assert email == "legacy.mixed@example.com"


async def test_upgrade_given_case_insensitive_duplicates_will_abort_and_list_them(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    first = await api_user_factory.create()
    second = await api_user_factory.create()

    async with transactional_session_factory() as session:
        await _drop_email_lowercase_check(session)
        await session.execute(update(User).where(User.id == first.user_id).values(email="dup@example.com"))
        await session.execute(update(User).where(User.id == second.user_id).values(email="DUP@Example.com"))

        with pytest.raises(RuntimeError, match="dup@example.com"):
            await _run_upgrade(session)
