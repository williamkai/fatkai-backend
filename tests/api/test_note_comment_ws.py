# tests/api/test_note_comment_ws.py
"""留言 WebSocket endpoint 的連線生命週期測試（不可在長連線期間佔住 DB connection）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocket, WebSocketDisconnect, status
from redis.asyncio import Redis

from app.api.v1.endpoints.note import note_comment_ws
from app.core.exceptions import NotFoundError
from app.core.realtime import ConnectionManager
from app.use_cases.note.comment_use_case import CommentUseCase


def _ws() -> MagicMock:
    ws = MagicMock(spec=WebSocket)
    ws.client = SimpleNamespace(host="127.0.0.1")  # 僅需 host 屬性的簡單替身
    ws.headers = {}
    return ws


async def _run(ws: MagicMock, use_case: AsyncMock, hub: MagicMock) -> None:
    with patch.object(note_comment_ws, "check_rate_limit", AsyncMock(spec=note_comment_ws.check_rate_limit)):
        await note_comment_ws.note_comments_ws(ws, 1, use_case, hub, AsyncMock(spec=Redis))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_note_comments_ws_given_admission_passed_will_release_transaction_before_waiting() -> None:
    """通過可留言性檢查後，先 release_transaction 再進入等待迴圈，連線期間不佔用 DB connection。"""
    events: list[str] = []
    ws = _ws()
    ws.receive_text = AsyncMock(side_effect=lambda: (events.append("receive"), _raise_disconnect())[1])
    use_case = AsyncMock(spec=CommentUseCase)
    use_case.ensure_commentable_note = AsyncMock(side_effect=lambda _id: events.append("ensure"))
    use_case.release_transaction = AsyncMock(side_effect=lambda: events.append("release"))
    hub = MagicMock(spec=ConnectionManager)
    hub.can_connect = MagicMock(return_value=True)

    await _run(ws, use_case, hub)

    assert events == ["ensure", "release", "receive"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_note_comments_ws_given_note_not_found_will_close_without_holding_connection() -> None:
    """不可留言的筆記：以 1008 關閉並結束，不進入等待迴圈。"""
    ws = _ws()
    use_case = AsyncMock(spec=CommentUseCase)
    use_case.ensure_commentable_note = AsyncMock(side_effect=NotFoundError("找不到筆記"))
    hub = MagicMock(spec=ConnectionManager)

    await _run(ws, use_case, hub)

    ws.close.assert_awaited_once()
    ws.receive_text.assert_not_awaited()
    hub.connect.assert_not_called()


def _raise_disconnect() -> None:
    raise WebSocketDisconnect()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_note_comments_ws_given_client_sends_frame_will_close_with_policy_violation() -> None:
    """留言 WS 不接受客戶端訊息，收到任何 frame 即關閉連線。"""
    ws = _ws()
    ws.receive_text = AsyncMock(return_value="x" * 100)
    use_case = AsyncMock(spec=CommentUseCase)
    hub = MagicMock(spec=ConnectionManager)
    hub.can_connect = MagicMock(return_value=True)

    await _run(ws, use_case, hub)

    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)
    hub.disconnect.assert_called_once_with(ws)
