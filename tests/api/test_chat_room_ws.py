"""chat_room_ws 端點層級測試（deep-code-review 殘餘風險：WS 層本身無測試）。

直接呼叫 endpoint coroutine 並以 mock 取代所有依賴（websocket／room_service／
message_service／auth_service／hub／redis），驗證 accept-before-close 順序、
各種提早關閉分支的 close code，以及 connect/disconnect 的 finally 清理是否
在正常斷線與例外狀況下都會執行。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import WebSocketDisconnect, status

from app.api.v1.endpoints.chat.chat_room_ws import _notify_offline_members, chat_room_ws
from app.core.exceptions import (
    AuthenticationError,
    ChatRoomBannedError,
    ChatRoomPasswordError,
    NotFoundError,
)
from app.core.realtime.connection_manager import ConnectionManager
from app.features.auth.services.auth_service import AuthService
from app.features.chat.constants import (
    CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS,
    CHAT_WS_CLOSE_BANNED,
    CHAT_WS_CLOSE_PASSWORD_INCORRECT,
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
    ws = AsyncMock()
    ws.headers = {}
    ws.client = SimpleNamespace(host="1.2.3.4")
    ws.scope = {"path": "/v1/chat/rooms/1/ws"}
    ws.cookies = {"access_token": "dummy"}
    ws.accept = AsyncMock()
    ws.close = AsyncMock()
    ws.send_text = AsyncMock()
    ws.receive_text = AsyncMock(side_effect=WebSocketDisconnect())
    return ws


def _ok_redis() -> AsyncMock:
    """建立一個讓 check_rate_limit 判定「未超過限制」的 Redis mock（pipeline 為同步呼叫）。"""
    redis = AsyncMock()
    pipe = MagicMock()
    pipe.execute = AsyncMock(return_value=[0, 1, 1, True])  # zcard 結果（index 2）= 1，未超過限制
    redis.pipeline = MagicMock(return_value=pipe)
    redis.hincrby = AsyncMock(return_value=1)
    redis.expire = AsyncMock(return_value=True)
    redis.hgetall = AsyncMock(return_value={})
    redis.publish = AsyncMock()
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
    pipe = MagicMock()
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
    # 兩次寫入都必須續 TTL，否則完全沒有其他連線異動的房間永遠不會過期（殘餘風險迴歸測試）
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
    """殘餘風險迴歸測試：`_mark_offline` 本身因 Redis 斷線拋例外時，`hub.disconnect()`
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
    """M-06 迴歸測試：`_mark_online` 因 Redis 失敗未能成功 +1 時，斷線的 `_mark_offline`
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
async def test_notify_offline_members_will_execute_use_case_with_message_fields() -> None:
    use_case = AsyncMock(spec=NotifyOfflineMembersUseCase)

    await _notify_offline_members(use_case, room_id=1, sender_user_id=9, message=_message())

    use_case.execute.assert_awaited_once_with(1, 9, "小明", "hi")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_notify_offline_members_given_use_case_failure_will_not_raise() -> None:
    """M-01 迴歸：推播是訊息送出後的附加效果，失敗不能影響訊息本身已經送出成功的結果。"""
    use_case = AsyncMock(spec=NotifyOfflineMembersUseCase)
    use_case.execute = AsyncMock(side_effect=RuntimeError("push provider down"))

    await _notify_offline_members(use_case, room_id=1, sender_user_id=9, message=_message())
