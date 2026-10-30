"""chat_room_ws 端點層級測試。

直接呼叫 endpoint coroutine 並以 mock 取代所有依賴（websocket／room_service／
message_service／auth_service／hub／redis），驗證 accept-before-close 順序、
各種提早關閉分支的 close code，以及 connect/disconnect 的 finally 清理是否
在正常斷線與例外狀況下都會執行。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import WebSocket, WebSocketDisconnect, status
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from sqlalchemy.exc import OperationalError
from starlette.websockets import WebSocketState

from app.api.v1.endpoints.chat.chat_room_ws import _notify_offline_members, _watch_session, chat_room_ws
from app.core.exceptions import (
    AuthenticationError,
    BusinessError,
    ChatRoomBannedError,
    ChatRoomPasswordError,
    ChatRoomPasswordLockedError,
    DatabaseError,
    NotFoundError,
    RedisUnavailableError,
    TokenExpiredError,
)
from app.core.exceptions.types import RateLimitError
from app.core.realtime.connection_manager import ConnectionManager
from app.features.auth.services.auth_service import AuthService
from app.features.chat.constants import (
    CHAT_MESSAGE_CONTENT_MAX_LENGTH,
    CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS,
    CHAT_WS_CLOSE_BANNED,
    CHAT_WS_CLOSE_PASSWORD_INCORRECT,
    CHAT_WS_CLOSE_PASSWORD_LOCKED,
    ChatEventType,
)
from app.features.chat.schemas.chat_message_schema import ChatMessageRead
from app.features.chat.services.chat_message_service import ChatMessageService
from app.features.chat.services.chat_room_service import ChatRoomService
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from app.use_cases.chat import NotifyOfflineMembersUseCase
from app.utils.date_utils import now_utc


def _token(user_id: int = 1) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])


def _ws() -> AsyncMock:
    ws = AsyncMock(spec=WebSocket)
    ws.headers = {}
    ws.client = SimpleNamespace(host="1.2.3.4")
    ws.scope = {"path": "/v1/chat/rooms/1/ws"}
    ws.cookies = {"access_token": "dummy"}
    ws.client_state = WebSocketState.CONNECTED
    ws.receive_text.side_effect = WebSocketDisconnect()
    return ws


def _ok_redis() -> AsyncMock:
    """建立一個讓 check_rate_limit 判定「未超過限制」的 Redis mock（pipeline 為同步呼叫）。"""
    redis = AsyncMock(spec=Redis)
    pipe = MagicMock(spec=Pipeline)
    pipe.execute = AsyncMock(return_value=[0, 1, 1, True])  # zcard 結果（index 2）= 1，未超過限制
    redis.pipeline = MagicMock(return_value=pipe)
    redis.hincrby = AsyncMock(return_value=1)
    redis.expire = AsyncMock(return_value=True)
    redis.hgetall = AsyncMock(return_value={})
    redis.publish = AsyncMock()  # redis-py 指令為同步簽名，spec 後需明確指定為 AsyncMock
    return redis


@dataclass(slots=True)
class _Deps:
    room_service: AsyncMock
    message_service: AsyncMock
    auth_service: AsyncMock
    hub: MagicMock
    redis: AsyncMock
    notify_offline_members_use_case: AsyncMock


def _deps() -> _Deps:
    return _Deps(
        room_service=AsyncMock(spec=ChatRoomService),
        message_service=AsyncMock(spec=ChatMessageService),
        auth_service=AsyncMock(spec=AuthService),
        hub=MagicMock(spec=ConnectionManager),
        redis=_ok_redis(),
        notify_offline_members_use_case=AsyncMock(spec=NotifyOfflineMembersUseCase),
    )


async def _call(ws: AsyncMock, deps: _Deps) -> None:
    await chat_room_ws(
        ws,
        1,
        deps.room_service,
        deps.message_service,
        deps.auth_service,
        deps.hub,
        deps.redis,
        deps.notify_offline_members_use_case,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_connect_rate_limited_will_accept_then_close_with_try_again_later() -> None:
    """accept() 必須先發生，才能讓自訂 close code 真正送達（見 endpoint 註解）；
    rate limit 超過時不得呼叫 room_service.authorize_and_join。"""
    ws = _ws()
    deps = _deps()
    pipe = MagicMock(spec=Pipeline)
    # 測試模式的 chat_ws_connect_times 放寬至 10000（見 config.py 測試模式限流設定），
    # zcard 結果（index 2）須遠超過此值才會觸發 RateLimitError。
    pipe.execute = AsyncMock(return_value=[0, 1, 20000, True])
    deps.redis.pipeline = MagicMock(return_value=pipe)

    await _call(ws, deps)

    ws.accept.assert_awaited_once()
    ws.close.assert_awaited_once_with(code=status.WS_1013_TRY_AGAIN_LATER)
    deps.room_service.authorize_and_join.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_invalid_auth_will_close_with_policy_violation() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(side_effect=AuthenticationError())

    await _call(ws, deps)

    ws.accept.assert_awaited_once()
    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)
    deps.room_service.authorize_and_join.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_auth_redis_unavailable_will_close_with_try_again_later() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(side_effect=RedisUnavailableError())

    await _call(ws, deps)

    ws.accept.assert_awaited_once()
    ws.close.assert_awaited_once_with(code=status.WS_1013_TRY_AGAIN_LATER)
    deps.room_service.authorize_and_join.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_room_not_found_will_close_with_policy_violation() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(side_effect=NotFoundError())

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_banned_member_will_close_with_banned_code() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(side_effect=ChatRoomBannedError())

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=CHAT_WS_CLOSE_BANNED)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_wrong_password_will_close_with_password_incorrect_code() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(side_effect=ChatRoomPasswordError())

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=CHAT_WS_CLOSE_PASSWORD_INCORRECT)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_password_locked_will_close_with_password_locked_code() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(side_effect=ChatRoomPasswordLockedError())

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=CHAT_WS_CLOSE_PASSWORD_LOCKED)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_room_at_capacity_will_close_with_try_again_later() -> None:
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=False)

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=status.WS_1013_TRY_AGAIN_LATER)
    deps.hub.connect.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_capacity_taken_during_presence_await_will_close_without_hub_connect() -> None:
    """Presence await 期間名額被其他握手佔滿，登記前重檢須拒絕並補償上線計數。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token())
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(side_effect=[True, False])

    await _call(ws, deps)

    ws.close.assert_awaited_once_with(code=status.WS_1013_TRY_AGAIN_LATER)
    deps.hub.connect.assert_not_called()
    deps.hub.disconnect.assert_called_once_with(ws)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_normal_disconnect_will_mark_online_then_offline_and_disconnect() -> None:
    """happy path：連線成功後立即斷線（WebSocketDisconnect），finally 必須執行上線/下線清理。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=7))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)

    await _call(ws, deps)

    deps.hub.connect.assert_called_once()
    connect_kwargs = deps.hub.connect.call_args.kwargs
    assert connect_kwargs.get("user_id") == 7
    deps.hub.disconnect.assert_called_once_with(ws)
    # hincrby 呼叫兩次：連線時 +1（_mark_online）、斷線時 -1（_mark_offline）
    assert deps.redis.hincrby.await_count == 2
    online_call, offline_call = deps.redis.hincrby.await_args_list
    assert online_call.args[-1] == 1
    # 兩次寫入都必須續 TTL，否則完全沒有其他連線異動的房間永遠不會過期
    assert deps.redis.expire.await_count == 2
    for expire_call in deps.redis.expire.await_args_list:
        assert expire_call.args[-1] == CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS
    assert offline_call.args[-1] == -1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_joined_will_send_joined_event_after_hub_connect() -> None:
    """race condition 迴歸測試：websocket.accept() 讓瀏覽器端 onopen 立刻觸發，但
    authorize_and_join（含第一次加入時的 member INSERT）是非同步的；前端不能靠 onopen 判斷
    「成員資格已存在」，必須等 joined 事件。這裡驗證 joined 事件確實在 hub.connect() 之後才送出
    （此時 authorize_and_join 早已 commit），且是直接 send_text 給這個連線本身。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=7))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)

    connect_order: list[str] = []
    deps.hub.connect = MagicMock(side_effect=lambda *a, **kw: connect_order.append("hub.connect"))  # noqa: ARG005
    ws.send_text = AsyncMock(side_effect=lambda _: connect_order.append("send_text"))

    await _call(ws, deps)

    assert connect_order == ["hub.connect", "send_text"]
    ws.send_text.assert_awaited_once()
    payload = json.loads(ws.send_text.await_args.args[0])
    assert payload == {"event": ChatEventType.JOINED.value, "data": {}}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_joined_send_failure_will_release_online_state_and_hub_connection() -> None:
    ws = _ws()
    ws.send_text = AsyncMock(side_effect=RuntimeError("send failed"))
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)

    with pytest.raises(RuntimeError, match="send failed"):
        await _call(ws, deps)

    deps.hub.disconnect.assert_called_once_with(ws)
    assert [call.args[-1] for call in deps.redis.hincrby.await_args_list] == [1, -1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_unexpected_exception_in_receive_loop_will_still_mark_offline() -> None:
    """finally 區塊必須確保即使收訊迴圈拋出非 WebSocketDisconnect 的例外（例如
    ChatMessageService.send_message 內部 publish_event 失敗），仍會執行離線清理與 hub.disconnect。"""
    ws = _ws()
    ws.receive_text = AsyncMock(side_effect=RuntimeError("boom"))
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)

    with pytest.raises(RuntimeError, match="boom"):
        await _call(ws, deps)

    deps.hub.disconnect.assert_called_once_with(ws)
    assert deps.redis.hincrby.await_count == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_mark_offline_redis_failure_will_still_disconnect_from_hub() -> None:
    """`_mark_offline` 本身因 Redis 斷線拋例外時，`hub.disconnect()`
    仍必須執行，否則該 WebSocket 永遠留在單一 worker 的記憶體連線清單造成洩漏。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=11))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)
    # 第一次 hincrby（_mark_online）成功；第二次（_mark_offline）模擬 Redis 斷線失敗。
    deps.redis.hincrby = AsyncMock(side_effect=[1, ConnectionError("redis down")])

    await _call(ws, deps)

    deps.hub.disconnect.assert_called_once_with(ws)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_mark_online_redis_failure_will_not_decrement_on_disconnect() -> None:
    """`_mark_online` 因 Redis 失敗未能成功 +1 時，斷線的 `_mark_offline`
    不應再執行 -1，否則計數器會被打成負值，讓仍在線的其他使用者被 `_online_user_ids` 誤判為離線。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=13))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)
    deps.redis.hincrby = AsyncMock(side_effect=ConnectionError("redis down"))

    await _call(ws, deps)

    deps.hub.connect.assert_called_once()
    deps.hub.disconnect.assert_called_once_with(ws)
    # 唯一一次 hincrby 呼叫就是失敗的 _mark_online；_mark_offline 完全不應被呼叫。
    assert deps.redis.hincrby.await_count == 1


def _message(*, display_name: str | None = "小明", content: str | None = "hi") -> ChatMessageRead:
    return ChatMessageRead(
        id=1,
        room_id=1,
        user_id=9,
        display_name=display_name,
        is_deleted=False,
        content=content,
        created_at=now_utc(),
        updated_at=now_utc(),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_notify_offline_members_given_message_will_execute_use_case_with_message_fields() -> None:
    use_case = AsyncMock(spec=NotifyOfflineMembersUseCase)

    await _notify_offline_members(use_case, room_id=1, sender_user_id=9, message=_message())

    use_case.execute.assert_awaited_once_with(1, 9, "小明", "hi")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_notify_offline_members_given_use_case_failure_will_not_raise() -> None:
    """推播是訊息送出後的附加效果，失敗不能影響訊息本身已經送出成功的結果。"""
    use_case = AsyncMock(spec=NotifyOfflineMembersUseCase)
    use_case.execute = AsyncMock(side_effect=RuntimeError("push provider down"))

    await _notify_offline_members(use_case, room_id=1, sender_user_id=9, message=_message())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_handshake_and_frames_will_release_transaction_before_each_wait() -> None:
    """握手後與每個 frame 處理完（含錯誤 frame）都要結束 transaction，再等待下一個 frame。"""
    events: list[str] = []
    ws = _ws()

    async def receive() -> str:
        events.append("receive")
        if events.count("receive") == 1:
            return "not-json"  # 格式錯誤 frame：只回錯誤，不寫 DB
        raise WebSocketDisconnect()

    ws.receive_text = AsyncMock(side_effect=receive)
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.room_service.release_transaction = AsyncMock(side_effect=lambda: events.append("release"))
    deps.hub.can_connect = MagicMock(return_value=True)

    await _call(ws, deps)

    assert events == ["release", "receive", "release", "receive"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_expire_fails_after_hincrby_will_still_decrement_on_disconnect() -> None:
    """HINCRBY 已成功但 EXPIRE 失敗時，計數器已被 +1，斷線時必須對稱 -1，否則使用者永遠顯示在線。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)
    deps.redis.expire = AsyncMock(side_effect=[ConnectionError("redis down"), True])

    await _call(ws, deps)

    assert [call.args[-1] for call in deps.redis.hincrby.await_args_list] == [1, -1]
    deps.hub.disconnect.assert_called_once_with(ws)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_cancelled_during_mark_online_will_compensate_counter() -> None:
    """HINCRBY 成功後在 EXPIRE／推播階段被取消，需補償 -1 再讓取消往外傳。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)
    deps.redis.expire = AsyncMock(side_effect=[asyncio.CancelledError(), True])

    with pytest.raises(asyncio.CancelledError):
        await _call(ws, deps)

    assert [call.args[-1] for call in deps.redis.hincrby.await_args_list] == [1, -1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_watch_session_given_revoked_token_will_close_connection_with_policy_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """閒置的長連線也要定期重驗撤銷（登出／權限變更），不能等到下次發言才發現。"""
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    ws = _ws()
    auth_service = AsyncMock(spec=AuthService)
    auth_service.assert_session_not_revoked_detached = AsyncMock(side_effect=AuthenticationError())

    await _watch_session(ws, auth_service, _token(5))

    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_watch_session_given_redis_unavailable_will_keep_connection_and_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Redis 暫時不可用不能誤斷合法連線；下一輪重試，之後正常就不關閉。"""
    sleeps = 0

    async def fake_sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    ws = _ws()
    auth_service = AsyncMock(spec=AuthService)
    auth_service.assert_session_not_revoked_detached = AsyncMock(side_effect=[RedisUnavailableError(), None])

    with pytest.raises(asyncio.CancelledError):
        await _watch_session(ws, auth_service, _token(5))

    assert auth_service.assert_session_not_revoked_detached.await_count == 2
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_watch_session_given_database_error_will_keep_running_and_recheck_next_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非預期例外（如 DatabaseError）不得讓 watcher 靜默結束；下一輪仍重驗，之後撤銷仍會關閉連線。"""
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    ws = _ws()
    auth_service = AsyncMock(spec=AuthService)
    auth_service.assert_session_not_revoked_detached = AsyncMock(
        side_effect=[DatabaseError(), None, TokenExpiredError()]
    )

    await _watch_session(ws, auth_service, _token(5))

    assert auth_service.assert_session_not_revoked_detached.await_count == 3
    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_watch_session_given_revoked_token_will_not_use_request_scoped_revocation_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """watcher 只能走獨立 Session 的重驗入口，不得呼叫使用請求共用 Session 的版本。"""
    monkeypatch.setattr(asyncio, "sleep", AsyncMock(spec=asyncio.sleep))
    ws = _ws()
    auth_service = AsyncMock(spec=AuthService)
    auth_service.assert_session_not_revoked_detached = AsyncMock(side_effect=TokenExpiredError())

    await _watch_session(ws, auth_service, _token(5))

    auth_service.assert_session_not_revoked.assert_not_awaited()
    ws.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_connected_will_stop_session_watcher_on_disconnect() -> None:
    """連線結束時要取消背景重驗任務，不留下孤兒 task。"""
    ws = _ws()
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)

    await _call(ws, deps)
    await asyncio.sleep(0)

    leftover = [t for t in asyncio.all_tasks() if t.get_coro().__name__ == "_watch_session"]  # type: ignore[union-attr]
    assert leftover == []


def _frames(*raw_frames: str) -> AsyncMock:
    """依序吐出 inbound frame，最後以 WebSocketDisconnect 結束收訊迴圈。"""
    return AsyncMock(side_effect=[*raw_frames, WebSocketDisconnect()])


def _connected_deps() -> _Deps:
    deps = _deps()
    deps.auth_service.get_current_user = AsyncMock(return_value=_token(user_id=9))
    deps.room_service.authorize_and_join = AsyncMock(return_value=SimpleNamespace(id=1))
    deps.hub.can_connect = MagicMock(return_value=True)
    return deps


def _sent_events(ws: AsyncMock) -> list[dict[str, object]]:
    return [json.loads(call.args[0]) for call in ws.send_text.await_args_list]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_valid_frame_will_send_message_then_notify_offline_members_in_order() -> None:
    """有效 frame 先寫入訊息，成功後才通知離線成員（兩段有先後）。"""
    events: list[str] = []
    ws = _ws()
    ws.receive_text = _frames('{"content": "大家好"}')
    deps = _connected_deps()

    async def send_message(*_args: object) -> ChatMessageRead:
        events.append("send")
        return _message(content="大家好")

    async def notify(*_args: object) -> None:
        events.append("notify")

    deps.message_service.send_message = AsyncMock(side_effect=send_message)
    deps.notify_offline_members_use_case.execute = AsyncMock(side_effect=notify)

    await _call(ws, deps)

    assert events == ["send", "notify"]
    call = deps.message_service.send_message.await_args
    assert call is not None
    assert call.args[2].content == "大家好"
    deps.notify_offline_members_use_case.execute.assert_awaited_once_with(1, 9, "小明", "大家好")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw", ["not-json", '{"content": ""}', '{"text": "欄位名稱錯"}'], ids=["bad-json", "empty", "wrong-key"]
)
async def test_chat_room_ws_given_invalid_frame_will_reply_error_only_to_sender_and_not_write(raw: str) -> None:
    """格式錯誤的 frame 只回錯誤給這條連線，不寫入、不通知、不斷線。"""
    ws = _ws()
    ws.receive_text = _frames(raw)
    deps = _connected_deps()

    await _call(ws, deps)

    assert {"event": "error", "data": {"message": "訊息格式錯誤"}} in _sent_events(ws)
    deps.message_service.send_message.assert_not_awaited()
    deps.notify_offline_members_use_case.execute.assert_not_awaited()
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [DatabaseError(), OperationalError("UPDATE", {}, Exception("lock timeout"))],
    ids=["app-database-error", "sqlalchemy-operational-error"],
)
async def test_chat_room_ws_given_send_database_error_will_reply_error_and_keep_connection(
    error: Exception,
) -> None:
    """寫入遇 DB 錯誤（含 lock_timeout／statement_timeout）只回 error 事件，不斷線，下一個 frame 仍可處理。"""
    ws = _ws()
    ws.receive_text = _frames('{"content": "hi", "client_id": "c1"}', '{"content": "again"}')
    deps = _connected_deps()
    deps.message_service.send_message = AsyncMock(side_effect=[error, _message(content="again")])

    await _call(ws, deps)

    expected = {"event": "error", "data": {"message": "暫時無法發送訊息，請稍後再試", "client_id": "c1"}}
    assert expected in _sent_events(ws)
    assert deps.message_service.send_message.await_count == 2
    deps.notify_offline_members_use_case.execute.assert_awaited_once()
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_send_rejected_will_reply_business_error_and_skip_notification() -> None:
    """訊息寫入被拒（例如未設暱稱）時，不可通知離線成員。"""
    ws = _ws()
    ws.receive_text = _frames('{"content": "hi"}')
    deps = _connected_deps()
    deps.message_service.send_message = AsyncMock(side_effect=BusinessError(message="請先設定暱稱才能發言"))

    await _call(ws, deps)

    assert {"event": "error", "data": {"message": "請先設定暱稱才能發言"}} in _sent_events(ws)
    deps.notify_offline_members_use_case.execute.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_send_rate_limit_exceeded_will_reply_error_and_keep_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """每連線發言頻率超限時只回錯誤給這條連線，不寫入、不通知、不斷線。"""

    async def limited(*_args: object, bucket: str, **_kwargs: object) -> None:
        if bucket == "chat_message_send":
            raise RateLimitError()

    monkeypatch.setattr("app.api.v1.endpoints.chat.chat_room_ws.check_rate_limit", limited)
    ws = _ws()
    ws.receive_text = _frames('{"content": "太快了"}')
    deps = _connected_deps()

    await _call(ws, deps)

    assert {"event": "error", "data": {"message": "發言太快，請稍後再試"}} in _sent_events(ws)
    deps.message_service.send_message.assert_not_awaited()
    deps.notify_offline_members_use_case.execute.assert_not_awaited()
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_content_over_limit_will_reply_format_error_and_not_write() -> None:
    """越界內容（超過 CHAT_MESSAGE_CONTENT_MAX_LENGTH）與格式錯誤同樣只回錯誤、不寫入。"""
    ws = _ws()
    ws.receive_text = _frames(json.dumps({"content": "x" * (CHAT_MESSAGE_CONTENT_MAX_LENGTH + 1)}))
    deps = _connected_deps()

    await _call(ws, deps)

    assert {"event": "error", "data": {"message": "訊息格式錯誤"}} in _sent_events(ws)
    deps.message_service.send_message.assert_not_awaited()
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_push_notification_fails_after_message_sent_will_keep_connection_and_message() -> None:
    """訊息已成功寫入後離線推播失敗，不撤銷訊息結果、不斷線，後續 frame 仍可處理。"""
    ws = _ws()
    ws.receive_text = _frames('{"content": "第一則"}', '{"content": "第二則"}')
    deps = _connected_deps()
    deps.message_service.send_message = AsyncMock(return_value=_message(content="ok"))
    deps.notify_offline_members_use_case.execute = AsyncMock(side_effect=RuntimeError("push provider down"))

    await _call(ws, deps)

    assert deps.message_service.send_message.await_count == 2
    ws.close.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome", ["sent", "rejected", "invalid"], ids=["send-success", "send-rejected", "invalid-frame"]
)
async def test_chat_room_ws_given_each_frame_branch_will_release_transaction_before_next_wait(outcome: str) -> None:
    """成功寫入、被業務拒絕、格式錯誤三種 frame 分支處理完都要先釋放 transaction 才等下一個 frame。"""
    events: list[str] = []
    ws = _ws()
    frames = {
        "sent": '{"content": "hi"}',
        "rejected": '{"content": "hi"}',
        "invalid": "not-json",
    }
    receive_count = 0

    async def receive() -> str:
        nonlocal receive_count
        receive_count += 1
        events.append("receive")
        if receive_count == 1:
            return frames[outcome]
        raise WebSocketDisconnect()

    ws.receive_text = AsyncMock(side_effect=receive)
    deps = _connected_deps()
    if outcome == "rejected":
        deps.message_service.send_message = AsyncMock(side_effect=BusinessError(message="請先設定暱稱才能發言"))
    else:
        deps.message_service.send_message = AsyncMock(return_value=_message(content="hi"))
    deps.room_service.release_transaction = AsyncMock(side_effect=lambda: events.append("release"))

    await _call(ws, deps)

    assert events == ["release", "receive", "release", "receive"]


# ── client_id 與 message_ack ──────────────────────────────────────────────────────────

_CLIENT_ID = "3f2b8c1e-9a4d-4e6f-8b7a-1c2d3e4f5a6b"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_client_id_and_success_will_ack_sender_before_notifying_offline_members() -> None:
    """帶 client_id 的訊息寫入成功後只回 message_ack 給送出者，且早於離線通知。"""
    events: list[str] = []
    ws = _ws()
    ws.receive_text = _frames(json.dumps({"content": "大家好", "client_id": _CLIENT_ID}))
    deps = _connected_deps()

    async def notify(*_args: object) -> None:
        events.append("notify")

    async def record_send_text(text: str) -> None:
        if json.loads(text)["event"] == "message_ack":
            events.append("ack")

    ws.send_text = AsyncMock(side_effect=record_send_text)
    deps.notify_offline_members_use_case.execute = AsyncMock(side_effect=notify)
    deps.message_service.send_message = AsyncMock(return_value=_message(content="大家好"))

    await _call(ws, deps)

    assert events == ["ack", "notify"]
    sent_call = deps.message_service.send_message.await_args
    assert sent_call is not None
    assert sent_call.args[2].client_id == _CLIENT_ID


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_no_client_id_will_not_send_ack() -> None:
    ws = _ws()
    ws.receive_text = _frames('{"content": "舊版前端"}')
    deps = _connected_deps()
    deps.message_service.send_message = AsyncMock(return_value=_message(content="舊版前端"))

    await _call(ws, deps)

    assert all(event["event"] != "message_ack" for event in _sent_events(ws))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_client_id_and_send_rejected_will_echo_client_id_in_error_without_ack() -> None:
    ws = _ws()
    ws.receive_text = _frames(json.dumps({"content": "hi", "client_id": _CLIENT_ID}))
    deps = _connected_deps()
    deps.message_service.send_message = AsyncMock(side_effect=BusinessError(message="請先設定暱稱才能發言"))

    await _call(ws, deps)

    events = _sent_events(ws)
    assert {"event": "error", "data": {"message": "請先設定暱稱才能發言", "client_id": _CLIENT_ID}} in events
    assert all(event["event"] != "message_ack" for event in events)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chat_room_ws_given_client_id_and_rate_limited_will_echo_client_id_in_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def limited(*_args: object, bucket: str, **_kwargs: object) -> None:
        if bucket == "chat_message_send":
            raise RateLimitError()

    monkeypatch.setattr("app.api.v1.endpoints.chat.chat_room_ws.check_rate_limit", limited)
    ws = _ws()
    ws.receive_text = _frames(json.dumps({"content": "太快了", "client_id": _CLIENT_ID}))
    deps = _connected_deps()

    await _call(ws, deps)

    assert {"event": "error", "data": {"message": "發言太快，請稍後再試", "client_id": _CLIENT_ID}} in _sent_events(ws)
    deps.message_service.send_message.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "expected_client_id"),
    [
        (json.dumps({"content": "", "client_id": _CLIENT_ID}), _CLIENT_ID),
        (json.dumps({"content": "", "client_id": "x" * 37}), None),
        (json.dumps({"content": "", "client_id": "含有空白 與中文"}), None),
        (json.dumps({"content": "", "client_id": 123}), None),
        ("not-json", None),
    ],
    ids=["valid-id", "too-long", "bad-chars", "not-string", "not-json"],
)
async def test_chat_room_ws_given_invalid_frame_will_echo_only_well_formed_client_id(
    raw: str, expected_client_id: str | None
) -> None:
    ws = _ws()
    ws.receive_text = _frames(raw)
    deps = _connected_deps()

    await _call(ws, deps)

    expected: dict[str, str] = {"message": "訊息格式錯誤"}
    if expected_client_id is not None:
        expected["client_id"] = expected_client_id
    assert {"event": "error", "data": expected} in _sent_events(ws)
    deps.message_service.send_message.assert_not_awaited()
