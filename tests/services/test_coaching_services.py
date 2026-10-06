# tests/services/test_coaching_services.py
"""Coaching Service 單元測試：邀請狀態推導、撤銷／解除冪等、接受前的驗證規則。"""

from datetime import timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.coaching.constants import INVALID_INVITATION_MESSAGE, INVITATION_MAX_PENDING, InvitationStatus
from app.features.coaching.models import CoachingInvitation, CoachingRelationship
from app.features.coaching.repositories import CoachingInvitationRepository, CoachingRelationshipRepository
from app.features.coaching.services import CoachingInvitationService, CoachingRelationshipService
from app.utils.date_utils import now_utc

pytestmark = pytest.mark.unit


def build_coaching_invitation(**overrides: object) -> CoachingInvitation:
    """單元測試不載入完整 ORM mapper，以 SimpleNamespace 代替 CoachingInvitation。"""
    base: dict[str, object] = {
        "id": 5,
        "coach_user_id": 1,
        "expires_at": now_utc() + timedelta(days=1),
        "consent_version": 1,
        "revoked_at": None,
        "accepted_by_user_id": None,
        "accepted_at": None,
        "relationship_id": None,
        "created_at": now_utc(),
    }
    return cast(CoachingInvitation, SimpleNamespace(**(base | overrides)))


def build_coaching_relationship(**overrides: object) -> CoachingRelationship:
    base: dict[str, object] = {
        "id": 7,
        "consent_version": 1,
        "created_at": now_utc(),
        "ended_at": None,
        "ended_by_user_id": None,
    }
    return cast(CoachingRelationship, SimpleNamespace(**(base | overrides)))


def _invitation_service() -> tuple[CoachingInvitationService, AsyncMock, AsyncMock]:
    session = AsyncMock(spec=AsyncSession)
    repo = AsyncMock(spec=CoachingInvitationRepository)
    return CoachingInvitationService(session, repo), session, repo


def _relationship_service() -> tuple[CoachingRelationshipService, AsyncMock, AsyncMock]:
    session = AsyncMock(spec=AsyncSession)
    repo = AsyncMock(spec=CoachingRelationshipRepository)
    return CoachingRelationshipService(session, repo), session, repo


def test_derive_status_given_accepted_and_expired_will_stay_accepted() -> None:
    now = now_utc()
    invitation = build_coaching_invitation(
        coach_user_id=1,
        expires_at=now - timedelta(days=1),
        accepted_by_user_id=2,
        accepted_at=now - timedelta(days=2),
        relationship_id=10,
    )

    assert CoachingInvitationService.derive_status(invitation, now) is InvitationStatus.ACCEPTED


@pytest.mark.parametrize(
    ("revoked", "expires_in", "expected"),
    [
        (True, timedelta(days=1), InvitationStatus.REVOKED),
        (True, timedelta(days=-1), InvitationStatus.REVOKED),
        (False, timedelta(days=-1), InvitationStatus.EXPIRED),
        (False, timedelta(days=1), InvitationStatus.PENDING),
    ],
)
def test_derive_status_given_revoked_or_expiry_will_follow_fixed_order(
    revoked: bool, expires_in: timedelta, expected: InvitationStatus
) -> None:
    now = now_utc()
    invitation = build_coaching_invitation(
        coach_user_id=1,
        expires_at=now + expires_in,
        revoked_at=now if revoked else None,
    )

    assert CoachingInvitationService.derive_status(invitation, now) is expected


def test_ensure_pending_given_non_pending_invitation_will_raise_uniform_not_found() -> None:
    service, _, _ = _invitation_service()
    revoked = build_coaching_invitation(coach_user_id=1, expires_at=now_utc() + timedelta(days=1), revoked_at=now_utc())

    with pytest.raises(NotFoundError) as exc_info:
        service.ensure_pending(revoked)

    assert exc_info.value.message == INVALID_INVITATION_MESSAGE


def test_ensure_not_self_and_consent_current_given_violations_will_raise() -> None:
    invitation = build_coaching_invitation(coach_user_id=1, expires_at=now_utc() + timedelta(days=1), consent_version=1)

    with pytest.raises(BusinessError):
        CoachingInvitationService.ensure_not_self(invitation, 1)
    with pytest.raises(ConflictError):
        CoachingInvitationService.ensure_consent_current(invitation, 2)
    CoachingInvitationService.ensure_not_self(invitation, 2)
    CoachingInvitationService.ensure_consent_current(invitation, 1)


def test_accepted_relationship_id_for_given_other_user_will_return_none() -> None:
    now = now_utc()
    invitation = build_coaching_invitation(
        coach_user_id=1,
        expires_at=now + timedelta(days=1),
        accepted_by_user_id=2,
        accepted_at=now,
        relationship_id=10,
    )

    assert CoachingInvitationService.accepted_relationship_id_for(invitation, 2) == 10
    assert CoachingInvitationService.accepted_relationship_id_for(invitation, 3) is None


def test_hash_token_given_same_token_will_be_stable_and_not_equal_to_token() -> None:
    first = CoachingInvitationService.hash_token("abc")

    assert first == CoachingInvitationService.hash_token("abc")
    assert first != "abc"
    assert len(first) == 64


@pytest.mark.asyncio
async def test_get_for_use_given_unknown_token_will_raise_uniform_not_found() -> None:
    service, _, repo = _invitation_service()
    repo.get_by_token_hash.return_value = None

    with pytest.raises(NotFoundError) as exc_info:
        await service.get_for_use("missing-token")

    assert exc_info.value.message == INVALID_INVITATION_MESSAGE


@pytest.mark.asyncio
async def test_revoke_given_already_revoked_will_not_write_again() -> None:
    service, session, repo = _invitation_service()
    revoked_at = now_utc()
    invitation = build_coaching_invitation(
        coach_user_id=1, expires_at=now_utc() + timedelta(days=1), revoked_at=revoked_at
    )
    repo.get_owned.return_value = invitation

    result = await service.revoke(1, 5)

    assert result.status is InvitationStatus.REVOKED
    repo.update_instance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_given_pending_at_limit_will_conflict_without_inserting() -> None:
    service, session, repo = _invitation_service()
    repo.count_pending.return_value = INVITATION_MAX_PENDING

    with pytest.raises(ConflictError):
        await service.create(1)

    repo.create.assert_not_awaited()
    session.commit.assert_not_awaited()


async def test_create_given_pending_below_limit_will_insert_and_commit() -> None:
    service, session, repo = _invitation_service()
    repo.count_pending.return_value = INVITATION_MAX_PENDING - 1
    repo.create.return_value = build_coaching_invitation()

    result = await service.create(1)

    assert result.token
    repo.create.assert_awaited_once()
    session.commit.assert_awaited_once()


async def test_revoke_given_other_users_invitation_will_not_found() -> None:
    service, _, repo = _invitation_service()
    repo.get_owned.return_value = None

    with pytest.raises(NotFoundError):
        await service.revoke(2, 5)


@pytest.mark.asyncio
async def test_end_given_already_ended_will_keep_first_ended_at_without_commit() -> None:
    service, session, repo = _relationship_service()
    ended_at = now_utc()
    repo.get_for_participant.return_value = build_coaching_relationship(
        coach_user_id=1, trainee_user_id=2, ended_at=ended_at, ended_by_user_id=1, created_at=ended_at
    )

    result = await service.end(2, 7)

    assert result.ended_at == ended_at
    repo.update_instance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_end_given_non_participant_will_not_found() -> None:
    service, _, repo = _relationship_service()
    repo.get_for_participant.return_value = None

    with pytest.raises(NotFoundError):
        await service.end(3, 7)


@pytest.mark.asyncio
async def test_create_uncommitted_given_active_pair_will_conflict_before_insert() -> None:
    service, _, repo = _relationship_service()
    repo.get_active_pair.return_value = build_coaching_relationship(coach_user_id=1, trainee_user_id=2)

    with pytest.raises(ConflictError):
        await service._create_uncommitted(1, 2, 1)

    repo.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_uncommitted_given_unique_race_will_translate_to_conflict() -> None:
    service, session, repo = _relationship_service()
    repo.get_active_pair.return_value = None
    session.begin_nested = _NestedStub
    race = DatabaseError()
    race.__cause__ = IntegrityError("stmt", {}, Exception("duplicate"))
    repo.create.side_effect = race

    with pytest.raises(ConflictError):
        await service._create_uncommitted(1, 2, 1)


class _NestedStub:
    """模擬 session.begin_nested() 的 async context manager（不吞例外）。"""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_: object) -> bool:
        return False
