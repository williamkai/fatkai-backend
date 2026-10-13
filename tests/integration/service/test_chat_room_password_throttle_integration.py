"""私人聊天室密碼失敗節流的真實 Redis 整合測試（S17）：計數、鎖定、成功清除與 TTL。"""

from __future__ import annotations

import pytest
from redis.asyncio import Redis

from app.core.exceptions import ChatRoomPasswordError, ChatRoomPasswordLockedError
from app.database.redis import redis_manager
from app.features.chat.constants import (
    CHAT_PASSWORD_LOCK_SECONDS,
    CHAT_PASSWORD_MAX_FAILURES,
    chat_room_password_failures_key,
)
from app.features.chat.repositories import ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.services.chat_room_service import ChatRoomService
from app.shared.constants import RoleName
from app.shared.security import TokenUser, hash_password
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_chat_room

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_PASSWORD = "correct-pass"


def _token(user_id: int) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="j", role_name=RoleName.USER, active_modules=[])


async def _failures(redis: Redis, room_id: int, user_id: int) -> int:
    return int(await redis.get(chat_room_password_failures_key(room_id, user_id)) or 0)


async def test_authorize_and_join_given_repeated_wrong_passwords_will_lock_even_correct_password(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    guesser = await api_user_factory.create()

    async with transactional_session_factory() as session, redis_manager.get_client() as redis:
        room = build_chat_room(
            owner_id=owner.user_id, name="私人房", is_public=False, password_hash=hash_password(_PASSWORD)
        )
        session.add(room)
        await session.flush()
        service = ChatRoomService(session, ChatRoomRepository(session), ChatRoomMemberRepository(session), redis)

        for attempt in range(1, CHAT_PASSWORD_MAX_FAILURES + 1):
            with pytest.raises(ChatRoomPasswordError):
                await service.authorize_and_join(_token(guesser.user_id), room.id, f"wrong-pass-{attempt}")

        assert await _failures(redis, room.id, guesser.user_id) == CHAT_PASSWORD_MAX_FAILURES
        ttl = await redis.ttl(chat_room_password_failures_key(room.id, guesser.user_id))
        assert 0 < ttl <= CHAT_PASSWORD_LOCK_SECONDS

        with pytest.raises(ChatRoomPasswordLockedError):
            await service.authorize_and_join(_token(guesser.user_id), room.id, _PASSWORD)
        # 鎖定期間不再累計
        assert await _failures(redis, room.id, guesser.user_id) == CHAT_PASSWORD_MAX_FAILURES


async def test_authorize_and_join_given_correct_password_before_limit_will_join_and_clear_counter(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    joiner = await api_user_factory.create()

    async with transactional_session_factory() as session, redis_manager.get_client() as redis:
        room = build_chat_room(
            owner_id=owner.user_id, name="私人房", is_public=False, password_hash=hash_password(_PASSWORD)
        )
        session.add(room)
        await session.flush()
        service = ChatRoomService(session, ChatRoomRepository(session), ChatRoomMemberRepository(session), redis)

        for _ in range(CHAT_PASSWORD_MAX_FAILURES - 1):
            with pytest.raises(ChatRoomPasswordError):
                await service.authorize_and_join(_token(joiner.user_id), room.id, "wrong-pass-x")
        assert await _failures(redis, room.id, joiner.user_id) == CHAT_PASSWORD_MAX_FAILURES - 1

        joined = await service.authorize_and_join(_token(joiner.user_id), room.id, _PASSWORD)

        assert joined.id == room.id
        assert await _failures(redis, room.id, joiner.user_id) == 0


async def test_authorize_and_join_given_lock_for_one_user_will_not_affect_other_user_or_owner(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    locked = await api_user_factory.create()
    other = await api_user_factory.create()

    async with transactional_session_factory() as session, redis_manager.get_client() as redis:
        room = build_chat_room(
            owner_id=owner.user_id, name="私人房", is_public=False, password_hash=hash_password(_PASSWORD)
        )
        session.add(room)
        await session.flush()
        service = ChatRoomService(session, ChatRoomRepository(session), ChatRoomMemberRepository(session), redis)
        for _ in range(CHAT_PASSWORD_MAX_FAILURES):
            with pytest.raises(ChatRoomPasswordError):
                await service.authorize_and_join(_token(locked.user_id), room.id, "wrong-pass-x")

        assert (await service.authorize_and_join(_token(other.user_id), room.id, _PASSWORD)).id == room.id
        assert (await service.authorize_and_join(_token(owner.user_id), room.id, None)).id == room.id
