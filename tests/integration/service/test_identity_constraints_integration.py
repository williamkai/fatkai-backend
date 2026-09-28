"""User 身分相關的 PostgreSQL 約束：以真實 migration schema 驗證 unique／partial index（R-005、R-007、R-016）。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.models import UserRole
from app.shared.constants import RoleName
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import build_user, build_user_role, build_user_social_account

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _user_role_id(session: AsyncSession) -> int:
    role_id = await session.scalar(select(UserRole.id).where(UserRole.name == RoleName.USER))
    assert role_id is not None
    return role_id


async def _add_user(session: AsyncSession, *, username: str | None, email: str) -> int:
    user = build_user(role_id=await _user_role_id(session), username=username, email=email, password="password123")
    session.add(user)
    await session.flush()
    return user.id


async def test_social_account_given_same_provider_id_bound_twice_will_violate_unique_constraint(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-005：同一 (provider, provider_id) 綁到第二位 User 時由 DB unique constraint 拒絕。"""
    suffix = uuid4().hex[:8]
    async with transactional_session_factory() as session:
        first = await _add_user(session, username=None, email=f"social_a_{suffix}@example.com")
        second = await _add_user(session, username=None, email=f"social_b_{suffix}@example.com")
        session.add(build_user_social_account(user_id=first, provider="google", provider_id=f"sub-{suffix}"))
        await session.flush()

        with pytest.raises(IntegrityError, match="uq_social_account_provider"):
            async with session.begin_nested():
                session.add(build_user_social_account(user_id=second, provider="google", provider_id=f"sub-{suffix}"))
                await session.flush()


@pytest.mark.parametrize("field", ["email", "username"])
async def test_user_given_duplicate_email_or_username_will_violate_unique_index(
    transactional_session_factory: AsyncSessionFactory,
    field: str,
) -> None:
    """R-007：重複 email 或非空 username 由實際唯一索引拒絕。"""
    suffix = uuid4().hex[:8]
    async with transactional_session_factory() as session:
        await _add_user(session, username=f"dup_{suffix}", email=f"dup_{suffix}@example.com")
        username = f"dup_{suffix}" if field == "username" else f"other_{suffix}"
        email = f"dup_{suffix}@example.com" if field == "email" else f"other_{suffix}@example.com"

        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await _add_user(session, username=username, email=email)


async def test_user_given_multiple_null_usernames_will_be_allowed(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-007：OAuth 使用者可沒有 username，多筆 NULL 不違反唯一索引。"""
    suffix = uuid4().hex[:8]
    async with transactional_session_factory() as session:
        first = await _add_user(session, username=None, email=f"null_a_{suffix}@example.com")
        second = await _add_user(session, username=None, email=f"null_b_{suffix}@example.com")

    assert first != second


async def test_user_role_given_second_default_role_will_violate_partial_unique_index(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-016：已有 seeded user 預設角色時，第二筆 is_default=True 由 partial unique index 拒絕，原預設不變。"""
    async with transactional_session_factory() as session:
        with pytest.raises(IntegrityError, match="uq_user_roles_one_default"):
            async with session.begin_nested():
                session.add(build_user_role(name=f"legacy_{uuid4().hex[:8]}", is_default=True))
                await session.flush()

        default_names = (await session.scalars(select(UserRole.name).where(UserRole.is_default.is_(True)))).all()

    assert list(default_names) == [RoleName.USER.value]
