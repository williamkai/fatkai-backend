# tests/core/test_realtime_wire_contract.py
"""publisher → RealtimeSubscriber → ConnectionManager 的端對端 wire contract（R-090／R-091）。

以「真實」publish_event／publish_force_disconnect、真實 ConnectionManager 串起來：publisher 發出的字串
經 subscriber._dispatch 後，room 內的 socket 收到與發布時完全相同的信封；force-disconnect 不會被當成一般訊息轉發。
"""

import json
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from starlette.websockets import WebSocket

from app.core.realtime import publish_event, publish_force_disconnect
from app.core.realtime.connection_manager import ConnectionManager
from app.core.realtime.subscriber import RealtimeSubscriber
from app.features.chat.schemas.chat_room_schema import ChatRoomOnlineCountChanged

_ROOM = "chat:1:events"


def _ws() -> AsyncMock:
    return AsyncMock(spec=WebSocket)


class _CapturingRedis:
    """redis.publish 只把 (channel, payload) 記下來，模擬 Pub/Sub 頻道。"""

    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, payload: str) -> int:
        self.published.append((channel, payload))
        return 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_published_event_given_subscriber_dispatch_will_reach_only_that_rooms_sockets_unchanged() -> None:
    manager = ConnectionManager()
    in_room, other_room = _ws(), _ws()
    manager.connect(_ROOM, "1.1.1.1", in_room, user_id=1)
    manager.connect("chat:2:events", "2.2.2.2", other_room, user_id=2)
    redis = _CapturingRedis()
    subscriber = RealtimeSubscriber(AsyncMock(spec=Redis), manager, "chat:*:events")

    await publish_event(
        redis,  # type: ignore[arg-type]
        _ROOM,
        "online_count_changed",
        ChatRoomOnlineCountChanged(online_count=1, online_user_ids=[1]),
    )
    channel, payload = redis.published[0]
    await subscriber._dispatch(channel, payload)

    assert channel == _ROOM
    in_room.send_text.assert_awaited_once_with(payload)
    assert json.loads(payload) == {
        "event": "online_count_changed",
        "data": {"online_count": 1, "online_user_ids": [1]},
    }
    other_room.send_text.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_published_force_disconnect_given_subscriber_dispatch_will_close_user_and_not_forward_as_message() -> (
    None
):
    manager = ConnectionManager()
    kicked, bystander = _ws(), _ws()
    manager.connect(_ROOM, "1.1.1.1", kicked, user_id=7)
    manager.connect(_ROOM, "2.2.2.2", bystander, user_id=8)
    redis = _CapturingRedis()
    subscriber = RealtimeSubscriber(AsyncMock(spec=Redis), manager, "chat:*:events")

    await publish_force_disconnect(redis, _ROOM, user_id=7, code=4001)  # type: ignore[arg-type]
    await subscriber._dispatch(*redis.published[0])

    kicked.close.assert_awaited_once_with(code=4001)
    kicked.send_text.assert_not_awaited()
    bystander.close.assert_not_awaited()
    bystander.send_text.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_one_socket_fails_will_drop_it_and_still_deliver_to_the_rest() -> None:
    """R-091：單一 socket 送出失敗只移除該連線，同房間其他連線照常收到。"""
    manager = ConnectionManager()
    broken, healthy = _ws(), _ws()
    broken.send_text = AsyncMock(side_effect=RuntimeError("closed"))
    manager.connect(_ROOM, "1.1.1.1", broken, user_id=1)
    manager.connect(_ROOM, "2.2.2.2", healthy, user_id=2)

    await manager.broadcast_local(_ROOM, "hello")

    healthy.send_text.assert_awaited_once_with("hello")
    assert broken not in manager._meta
    assert healthy in manager._meta


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_other_room_will_not_leak_across_rooms() -> None:
    manager = ConnectionManager()
    room_a, room_b = _ws(), _ws()
    manager.connect("chat:1:events", "1.1.1.1", room_a, user_id=1)
    manager.connect("chat:2:events", "2.2.2.2", room_b, user_id=2)

    await manager.broadcast_local("chat:1:events", "only-a")

    room_a.send_text.assert_awaited_once_with("only-a")
    room_b.send_text.assert_not_awaited()
