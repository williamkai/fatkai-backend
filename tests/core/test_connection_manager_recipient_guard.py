# tests/core/test_connection_manager_recipient_guard.py
"""ConnectionManager.broadcast_local 投遞前重驗（Ban 通知遺失時，舊連線仍不得收到後續訊息）。"""

import asyncio
import importlib
from unittest.mock import AsyncMock

import pytest
from starlette.websockets import WebSocket

from app.core.realtime.connection_manager import ConnectionManager

_ROOM = "chat:1:events"
_REVOKED_CODE = 4001


def _ws() -> AsyncMock:
    return AsyncMock(spec=WebSocket)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_guard_denies_user_will_close_and_skip_only_that_socket() -> None:
    manager = ConnectionManager()
    allowed_ws, banned_ws = _ws(), _ws()
    manager.connect(_ROOM, "1.1.1.1", allowed_ws, user_id=1)
    manager.connect(_ROOM, "2.2.2.2", banned_ws, user_id=2)
    guard = AsyncMock(return_value={1})

    await manager.broadcast_local(_ROOM, "hello", recipient_guard=guard, revoked_close_code=_REVOKED_CODE)

    guard.assert_awaited_once_with(_ROOM, {1, 2})
    allowed_ws.send_text.assert_awaited_once_with("hello")
    banned_ws.send_text.assert_not_awaited()
    banned_ws.close.assert_awaited_once_with(code=_REVOKED_CODE)
    assert banned_ws not in manager._meta
    assert allowed_ws in manager._meta


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_socket_without_user_id_will_not_consult_guard() -> None:
    manager = ConnectionManager()
    anonymous_ws = _ws()
    manager.connect("note:1:comments", "1.1.1.1", anonymous_ws)
    guard = AsyncMock(return_value=set())

    await manager.broadcast_local("note:1:comments", "hi", recipient_guard=guard)

    guard.assert_not_awaited()
    anonymous_ws.send_text.assert_awaited_once_with("hi")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_guard_raises_will_skip_delivery_without_closing() -> None:
    """驗證本身失敗（例如 DB 暫時故障）時採 fail-closed：不投遞，但不因暫時性錯誤誤斷合法連線。"""
    manager = ConnectionManager()
    ws = _ws()
    manager.connect(_ROOM, "1.1.1.1", ws, user_id=1)
    guard = AsyncMock(side_effect=RuntimeError("db down"))

    await manager.broadcast_local(_ROOM, "hello", recipient_guard=guard)

    ws.send_text.assert_not_awaited()
    ws.close.assert_not_awaited()
    assert ws in manager._meta


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_no_guard_will_send_to_everyone() -> None:
    manager = ConnectionManager()
    ws = _ws()
    manager.connect(_ROOM, "1.1.1.1", ws, user_id=1)

    await manager.broadcast_local(_ROOM, "hello")

    ws.send_text.assert_awaited_once_with("hello")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_socket_send_hangs_will_drop_it_and_still_deliver_to_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """半開或慢速的 client 不得拖住整批廣播：逾時後移除該連線，其餘連線照常收到。"""
    # 套件同名匯出了 connection_manager 單例，故以 import_module 取得模組本身
    module = importlib.import_module("app.core.realtime.connection_manager")
    monkeypatch.setattr(module, "_SEND_TIMEOUT_SECONDS", 0.05)

    async def _hang(_message: str) -> None:
        await asyncio.sleep(10)

    manager = ConnectionManager()
    stuck_ws, healthy_ws = _ws(), _ws()
    stuck_ws.send_text.side_effect = _hang
    manager.connect(_ROOM, "1.1.1.1", stuck_ws, user_id=1)
    manager.connect(_ROOM, "2.2.2.2", healthy_ws, user_id=2)

    await manager.broadcast_local(_ROOM, "hello")

    healthy_ws.send_text.assert_awaited_once_with("hello")
    assert stuck_ws not in manager._meta
    assert healthy_ws in manager._meta


@pytest.mark.unit
@pytest.mark.asyncio
async def test_broadcast_local_given_multiple_stuck_sockets_will_time_out_concurrently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """3 條永不完成的 send_text 應並行逾時，總耗時接近單一逾時而非 3 倍。"""
    module = importlib.import_module("app.core.realtime.connection_manager")
    timeout = 0.2
    monkeypatch.setattr(module, "_SEND_TIMEOUT_SECONDS", timeout)

    async def _hang(_message: str) -> None:
        await asyncio.sleep(10)

    manager = ConnectionManager()
    stuck = [_ws() for _ in range(3)]
    for index, ws in enumerate(stuck):
        ws.send_text.side_effect = _hang
        manager.connect(_ROOM, f"1.1.1.{index}", ws, user_id=index + 1)

    started = asyncio.get_running_loop().time()
    await manager.broadcast_local(_ROOM, "hello")
    elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < timeout * 2
    assert all(ws not in manager._meta for ws in stuck)
