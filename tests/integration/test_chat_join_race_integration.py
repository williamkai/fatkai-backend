"""Chat 首次加入的併發案例（R-086／Q-012）：兩條獨立 DB 連線搶同一位使用者的第一次加入。

transactional harness 的 request Session 共用同一條連線，無法製造真正的鎖等待；這裡比照
Date Invite 的鎖交錯測試，用已提交的資料與兩個獨立 Session，並以 pg_blocking_pids 確認落敗方確實被阻塞。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ChatRoomBannedError
from app.database.postgres import AsyncSessionLocal
from app.features.chat.models import ChatRoom, ChatRoomMember
from app.features.chat.repositories import ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.services.chat_room_service import ChatRoomService
from app.features.user.models import User
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session")
async def committed_room(transactional_app: FastAPI) -> AsyncIterator[tuple[int, int, int]]:
    """已提交的 (room_id, owner_id, joiner_id)；結束時按 User 清除（房間與成員隨 FK CASCADE 移除）。"""
    factory = ApiUserFactory(AsyncSessionLocal)
    owner = await factory.create()
    joiner = await factory.create()
    try:
        async with AsyncSessionLocal.begin() as session:
            room = ChatRoom(owner_id=owner.user_id, name="併發房間", is_public=True)
            session.add(room)
            await session.flush()
            room_id = room.id
        yield room_id, owner.user_id, joiner.user_id
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(User).where(User.id.in_([owner.user_id, joiner.user_id])))


def _service(session: AsyncSession) -> ChatRoomService:
    return ChatRoomService(session, ChatRoomRepository(session), ChatRoomMemberRepository(session), AsyncMock())


def _joiner(user_id: int) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="j", role_name=RoleName.USER, active_modules=[])


async def _wait_until_blocked(pid: int | None) -> None:
    assert pid is not None
    async with asyncio.timeout(5), AsyncSessionLocal() as observer:
        while not await observer.scalar(select(func.pg_blocking_pids(pid))):
            await asyncio.sleep(0.01)


async def _member_rows(room_id: int, user_id: int) -> list[ChatRoomMember]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(ChatRoomMember).where(ChatRoomMember.room_id == room_id, ChatRoomMember.user_id == user_id)
        )
        return list(result.scalars().all())


async def test_authorize_and_join_given_race_loser_and_winner_banned_before_commit_will_reject_loser(
    committed_room: tuple[int, int, int],
) -> None:
    """Q-012：贏家的成員列（已被 Ban）提交後，被唯一索引擋下的落敗連線不可視為加入成功。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal() as winner, AsyncSessionLocal() as loser:
        winner.add(ChatRoomMember(room_id=room_id, user_id=joiner_id, banned_at=datetime(2026, 1, 1, tzinfo=UTC)))
        await winner.flush()
        loser_pid = await loser.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_join_result(loser, room_id, joiner_id))
            await _wait_until_blocked(loser_pid)
            assert not pending.done()
            await winner.commit()
        assert pending.result() == "banned"

    rows = await _member_rows(room_id, joiner_id)
    assert len(rows) == 1
    assert rows[0].banned_at is not None


async def test_authorize_and_join_given_race_loser_and_winner_active_will_join_without_duplicate_row(
    committed_room: tuple[int, int, int],
) -> None:
    """R-086：兩條連線同時搶第一次加入，恰好一筆成員列，落敗方握手成功。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal() as winner, AsyncSessionLocal() as loser:
        winner.add(ChatRoomMember(room_id=room_id, user_id=joiner_id))
        await winner.flush()
        loser_pid = await loser.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_join_result(loser, room_id, joiner_id))
            await _wait_until_blocked(loser_pid)
            await winner.commit()
        assert pending.result() == "joined"

    assert len(await _member_rows(room_id, joiner_id)) == 1


async def _join_result(session: AsyncSession, room_id: int, user_id: int) -> str:
    try:
        await _service(session).authorize_and_join(_joiner(user_id), room_id, None)
    except ChatRoomBannedError:
        await session.rollback()
        return "banned"
    return "joined"


async def test_release_transaction_given_existing_member_handshake_will_end_read_transaction(
    committed_room: tuple[int, int, int],
) -> None:
    """R-096／M-012：既有成員握手只有唯讀查詢，autobegin 的 transaction 會佔住連線；
    release_transaction 之後必須真的不在 transaction 內，連線才會歸還 pool。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal.begin() as session:
        session.add(ChatRoomMember(room_id=room_id, user_id=joiner_id))

    async with AsyncSessionLocal() as session:
        service = _service(session)
        await service.authorize_and_join(_joiner(joiner_id), room_id, None)
        held_before_release = session.in_transaction()

        await service.release_transaction()

        assert held_before_release is True
        assert session.in_transaction() is False
