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
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ChatRoomBannedError, NotFoundError
from app.database.postgres import AsyncSessionLocal
from app.features.chat.models import ChatRoomMember
from app.features.chat.repositories import ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.services.chat_room_service import ChatRoomService
from app.features.user.models import User
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from tests.utility.factory import ApiUserFactory, build_chat_room, build_chat_room_member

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
            room = build_chat_room(owner_id=owner.user_id, name="併發房間", is_public=True)
            session.add(room)
            await session.flush()
            room_id = room.id
        yield room_id, owner.user_id, joiner.user_id
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(User).where(User.id.in_([owner.user_id, joiner.user_id])))


def _service(session: AsyncSession) -> ChatRoomService:
    return ChatRoomService(
        session, ChatRoomRepository(session), ChatRoomMemberRepository(session), AsyncMock(spec=Redis)
    )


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
        winner.add(
            build_chat_room_member(room_id=room_id, user_id=joiner_id, banned_at=datetime(2026, 1, 1, tzinfo=UTC))
        )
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
        winner.add(build_chat_room_member(room_id=room_id, user_id=joiner_id))
        await winner.flush()
        loser_pid = await loser.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_join_result(loser, room_id, joiner_id))
            await _wait_until_blocked(loser_pid)
            await winner.commit()
        assert pending.result() == "joined"

    assert len(await _member_rows(room_id, joiner_id)) == 1


async def test_join_lifecycle_given_real_db_will_reuse_single_member_row_through_ban_and_unban(
    committed_room: tuple[int, int, int],
) -> None:
    """R-084：真實 DB／Service——首次加入建立單一成員列；重複加入重用同一列並保留 created_at；
    Ban 後拒絕加入；Unban 後可重用同一列。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal() as session:
        await _service(session).authorize_and_join(_joiner(joiner_id), room_id, None)
    first = (await _member_rows(room_id, joiner_id))[0]

    async with AsyncSessionLocal() as session:
        await _service(session).authorize_and_join(_joiner(joiner_id), room_id, None)
    rows = await _member_rows(room_id, joiner_id)
    assert [(row.id, row.created_at) for row in rows] == [(first.id, first.created_at)]

    async with AsyncSessionLocal.begin() as session:
        await session.execute(
            update(ChatRoomMember)
            .where(ChatRoomMember.id == first.id)
            .values(banned_at=datetime(2026, 1, 1, tzinfo=UTC))
        )
    async with AsyncSessionLocal() as session:
        assert await _join_result(session, room_id, joiner_id) == "banned"
    assert len(await _member_rows(room_id, joiner_id)) == 1

    async with AsyncSessionLocal.begin() as session:
        await session.execute(update(ChatRoomMember).where(ChatRoomMember.id == first.id).values(banned_at=None))
    async with AsyncSessionLocal() as session:
        assert await _join_result(session, room_id, joiner_id) == "joined"
    rows = await _member_rows(room_id, joiner_id)
    assert [row.id for row in rows] == [first.id]
    assert rows[0].banned_at is None


async def test_authorize_and_join_given_room_soft_deleted_while_joining_will_reject_and_not_create_member(
    committed_room: tuple[int, int, int],
) -> None:
    """R-086：加入者讀到有效 Room 後，房主的 soft-delete 先於加入者的共享列鎖提交，加入必須被拒且不留成員列。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal() as deleter, AsyncSessionLocal() as joiner:
        await ChatRoomRepository(deleter).soft_delete(room_id)  # 已更新但尚未提交：持有 Room 列鎖
        joiner_pid = await joiner.scalar(select(func.pg_backend_pid()))
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(_join_result(joiner, room_id, joiner_id))
            await _wait_until_blocked(joiner_pid)
            assert not pending.done()
            await deleter.commit()
        assert pending.result() == "not_found"

    assert await _member_rows(room_id, joiner_id) == []


async def _join_result(session: AsyncSession, room_id: int, user_id: int) -> str:
    try:
        await _service(session).authorize_and_join(_joiner(user_id), room_id, None)
    except ChatRoomBannedError:
        await session.rollback()
        return "banned"
    except NotFoundError:
        await session.rollback()
        return "not_found"
    return "joined"


async def test_release_transaction_given_existing_member_handshake_will_end_read_transaction(
    committed_room: tuple[int, int, int],
) -> None:
    """R-096／M-012：既有成員握手只有唯讀查詢，autobegin 的 transaction 會佔住連線；
    release_transaction 之後必須真的不在 transaction 內，連線才會歸還 pool。"""
    room_id, _, joiner_id = committed_room
    async with AsyncSessionLocal.begin() as session:
        session.add(build_chat_room_member(room_id=room_id, user_id=joiner_id))

    async with AsyncSessionLocal() as session:
        service = _service(session)
        await service.authorize_and_join(_joiner(joiner_id), room_id, None)
        held_before_release = session.in_transaction()

        await service.release_transaction()

        assert held_before_release is True
        assert session.in_transaction() is False
