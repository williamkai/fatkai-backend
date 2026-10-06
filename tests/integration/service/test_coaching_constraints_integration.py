# tests/integration/service/test_coaching_constraints_integration.py
"""Coaching 資料表約束整合測試：有方向的有效關係唯一、CHECK 不變條件、User 刪除連帶清除。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.coaching.models import CoachingInvitation, CoachingRelationship
from app.features.user.models import User
from app.utils.date_utils import now_utc
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_coaching_invitation, build_coaching_relationship

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _users(factory: ApiUserFactory, count: int) -> list[int]:
    return [(await factory.create()).user_id for _ in range(count)]


async def _flush_expecting_integrity_error(session: AsyncSession, instance: object) -> None:
    async with session.begin_nested():
        session.add(instance)
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_relationship_given_active_pair_twice_will_reject_but_allow_reverse_and_other_trainee(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach_id, trainee_id, other_id = await _users(api_user_factory, 3)
    async with transactional_session_factory() as session:
        session.add(build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id))
        await session.flush()

        session.add_all(
            [
                build_coaching_relationship(coach_user_id=trainee_id, trainee_user_id=coach_id),
                build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=other_id),
                build_coaching_relationship(coach_user_id=other_id, trainee_user_id=trainee_id),
            ]
        )
        await session.flush()
        await _flush_expecting_integrity_error(
            session, build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id)
        )


async def test_relationship_given_ended_pair_will_allow_new_active_relationship(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach_id, trainee_id = await _users(api_user_factory, 2)
    past = now_utc() - timedelta(days=3)
    async with transactional_session_factory() as session:
        session.add(
            build_coaching_relationship(
                coach_user_id=coach_id,
                trainee_user_id=trainee_id,
                created_at=past,
                ended_at=past + timedelta(days=1),
                ended_by_user_id=trainee_id,
            )
        )
        session.add(build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id))
        await session.flush()


async def test_relationship_given_invalid_rows_will_violate_check_constraints(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach_id, trainee_id, outsider_id = await _users(api_user_factory, 3)
    now = now_utc()
    invalid = [
        build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=coach_id),
        build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id, ended_at=now),
        build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id, ended_by_user_id=coach_id),
        build_coaching_relationship(
            coach_user_id=coach_id, trainee_user_id=trainee_id, ended_at=now, ended_by_user_id=outsider_id
        ),
        build_coaching_relationship(
            coach_user_id=coach_id,
            trainee_user_id=trainee_id,
            created_at=now,
            ended_at=now - timedelta(days=1),
            ended_by_user_id=coach_id,
        ),
    ]
    async with transactional_session_factory() as session:
        for row in invalid:
            await _flush_expecting_integrity_error(session, row)


async def test_invitation_given_invalid_rows_will_violate_check_constraints(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach_id, trainee_id = await _users(api_user_factory, 2)
    now = now_utc()
    future = now + timedelta(days=7)
    async with transactional_session_factory() as session:
        relationship = build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id)
        session.add(relationship)
        await session.flush()
        invalid = [
            build_coaching_invitation(coach_user_id=coach_id, expires_at=future, accepted_by_user_id=trainee_id),
            build_coaching_invitation(
                coach_user_id=coach_id,
                expires_at=future,
                revoked_at=now,
                accepted_by_user_id=trainee_id,
                accepted_at=now,
                relationship_id=relationship.id,
            ),
            build_coaching_invitation(
                coach_user_id=coach_id,
                expires_at=future,
                accepted_by_user_id=coach_id,
                accepted_at=now,
                relationship_id=relationship.id,
            ),
            build_coaching_invitation(coach_user_id=coach_id, expires_at=now - timedelta(days=1), created_at=now),
        ]
        for row in invalid:
            await _flush_expecting_integrity_error(session, row)
        valid_token = build_coaching_invitation(coach_user_id=coach_id, expires_at=future, token_hash="a" * 64)
        session.add(valid_token)
        await session.flush()
        await _flush_expecting_integrity_error(
            session, build_coaching_invitation(coach_user_id=coach_id, expires_at=future, token_hash="a" * 64)
        )


async def test_user_delete_given_coach_will_cascade_relationships_and_invitations(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach_id, trainee_id = await _users(api_user_factory, 2)
    async with transactional_session_factory() as session:
        relationship = build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id)
        session.add(relationship)
        session.add(build_coaching_invitation(coach_user_id=coach_id, expires_at=now_utc() + timedelta(days=7)))
        await session.flush()

        await session.execute(delete(User).where(User.id == coach_id))

        assert (await session.scalars(select(CoachingRelationship.id))).all() == []
        assert (await session.scalars(select(CoachingInvitation.id))).all() == []
        assert await session.get(User, trainee_id) is not None
