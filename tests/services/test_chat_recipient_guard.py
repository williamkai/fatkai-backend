# tests/services/test_chat_recipient_guard.py
"""ChatRecipientGuard 單元測試：投遞時重驗聊天室成員資格（含短 TTL 快取）。"""

from collections.abc import Callable
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.chat.realtime_guard import ChatRecipientGuard
from app.features.chat.repositories import ChatRoomMemberRepository

_CHANNEL = "chat:7:events"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _guard(active_ids: set[int], clock: Callable[[], float]) -> tuple[ChatRecipientGuard, AsyncMock]:
    repo = AsyncMock(spec=ChatRoomMemberRepository)
    repo.list_active_user_ids = AsyncMock(side_effect=lambda _room, ids: active_ids & set(ids))
    session = AsyncMock(spec=AsyncSession)
    session.__aenter__.return_value = session
    session.__aexit__.return_value = None
    guard = ChatRecipientGuard(
        session_factory=lambda: session,
        repo_factory=lambda _session: repo,
        recheck_seconds=5.0,
        clock=clock,
    )
    return guard, repo.list_active_user_ids


@pytest.mark.unit
@pytest.mark.asyncio
async def test_guard_given_banned_user_will_return_only_active_members() -> None:
    guard, query = _guard({1}, _Clock())

    allowed = await guard(_CHANNEL, {1, 2})

    assert allowed == {1}
    query.assert_awaited_once_with(7, {1, 2})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_guard_given_cached_active_user_within_ttl_will_not_query_again() -> None:
    clock = _Clock()
    guard, query = _guard({1}, clock)
    await guard(_CHANNEL, {1})

    clock.now += 4.9
    assert await guard(_CHANNEL, {1}) == {1}

    query.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_guard_given_cache_expired_will_recheck_and_detect_ban() -> None:
    clock = _Clock()
    active = {1}
    guard, query = _guard(active, clock)
    await guard(_CHANNEL, {1})

    active.clear()
    clock.now += 5.1

    assert await guard(_CHANNEL, {1}) == set()
    assert query.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_guard_given_denied_user_will_never_cache_denial() -> None:
    """只快取「有效」結果；被 Ban 的使用者每次都重查，Ban 解除或誤判都不會被快取住。"""
    guard, query = _guard(set(), _Clock())

    await guard(_CHANNEL, {2})
    await guard(_CHANNEL, {2})

    assert query.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_guard_given_malformed_channel_will_raise_value_error() -> None:
    guard, _query = _guard({1}, _Clock())

    with pytest.raises(ValueError, match="無法解析"):
        await guard("note:1:comments", {1})
