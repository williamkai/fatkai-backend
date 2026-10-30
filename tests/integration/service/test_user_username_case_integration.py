"""username 不分大小寫的查詢、註冊檢查與資料庫唯一性。"""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError
from app.database.redis import redis_manager
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.auth.services.user_provisioning_service import UserProvisioningService
from app.features.auth.use_cases.complete_registration_use_case import CompleteRegistrationUseCase
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize("username", ["kaicase", "KAICASE", "kAiCaSe"])
async def test_username_lookups_given_case_variant_will_match_and_preserve_stored_case(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    username: str,
) -> None:
    credentials = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await session.execute(update(User).where(User.id == credentials.user_id).values(username="KaiCase"))
        repo = UserRepository(session)

        found = await repo.get_by_username(username)
        conflicts = await repo.get_registration_conflicts(email="other@example.com", username=username)

        assert found is not None
        assert found.id == credentials.user_id
        assert found.username == "KaiCase"
        assert conflicts.username_exists is True
        assert conflicts.email_exists is False


async def test_user_username_given_case_collision_will_be_rejected_by_unique_index(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    first = await api_user_factory.create()
    second = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await session.execute(update(User).where(User.id == first.user_id).values(username="KaiCase"))
        with pytest.raises(IntegrityError, match="uq_users_username_lower"):
            await session.execute(update(User).where(User.id == second.user_id).values(username="kaicase"))


async def test_complete_registration_given_case_variant_taken_after_reservation_will_raise_conflict(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()
    provisioning = AsyncMock(spec=UserProvisioningService)
    async with transactional_session_factory() as session, redis_manager.get_client() as redis:
        pending_store = PendingRegistrationStore(redis)
        await pending_store.reserve_registration(
            token="pending-case-token",
            data={"email": "pending-case@example.com", "username": "kaicase"},
        )
        await session.execute(update(User).where(User.id == credentials.user_id).values(username="KaiCase"))
        use_case = CompleteRegistrationUseCase(session, UserRepository(session), provisioning, pending_store)

        with pytest.raises(ConflictError, match="此使用者名稱已被使用") as caught:
            await use_case.execute("pending-case-token", "Password123")

        assert caught.value.status_code == 409
        provisioning.provision_new_user_uncommitted.assert_not_awaited()
