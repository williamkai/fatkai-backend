"""chat_room_ws 握手層級測試：走真實的 FastAPI／Starlette WebSocket 路由，而不是直接呼叫 handler。

既有 test_chat_room_ws.py 直接以 mock 取代 websocket 與 Cookie；這裡讓 Starlette 真的解析
`Cookie` header、經過 router 與依賴注入，驗證「缺 Cookie 被拒」「Cookie 內的 token 確實傳給 AuthService」
「驗證失敗用 1008 關閉」這幾個認證邊界不會被改壞。其餘依賴以 override 替換，不連資料庫與 Redis。
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, status
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from starlette.websockets import WebSocketDisconnect

from app.api.dependencies.providers.core import get_connection_manager, get_redis
from app.api.dependencies.providers.services import get_auth_service, get_chat_message_service, get_chat_room_service
from app.api.dependencies.providers.use_cases import get_notify_offline_members_use_case
from app.api.v1.endpoints.chat import chat_room_ws
from app.core.exceptions import AuthenticationError, ChatRoomBannedError
from app.core.realtime.connection_manager import ConnectionManager
from app.features.auth.services.auth_service import AuthService
from app.features.chat.constants import CHAT_WS_CLOSE_BANNED
from app.features.chat.services.chat_message_service import ChatMessageService
from app.features.chat.services.chat_room_service import ChatRoomService
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from app.use_cases.chat import NotifyOfflineMembersUseCase


class _Harness:
    def __init__(self) -> None:
        self.auth_service = AsyncMock(spec=AuthService)
        self.room_service = AsyncMock(spec=ChatRoomService)
        self.app = FastAPI()
        self.app.include_router(chat_room_ws.router, prefix="/chat/rooms")
        overrides = self.app.dependency_overrides
        overrides[get_auth_service] = lambda: self.auth_service
        overrides[get_chat_room_service] = lambda: self.room_service
        message_service = AsyncMock(spec=ChatMessageService)
        hub = MagicMock(spec=ConnectionManager)
        redis = AsyncMock(spec=Redis)
        notify = AsyncMock(spec=NotifyOfflineMembersUseCase)
        overrides[get_chat_message_service] = lambda: message_service
        overrides[get_connection_manager] = lambda: hub
        overrides[get_redis] = lambda: redis
        overrides[get_notify_offline_members_use_case] = lambda: notify


@pytest.fixture
def harness() -> Iterator[_Harness]:
    with patch.object(chat_room_ws, "check_rate_limit", AsyncMock(spec=chat_room_ws.check_rate_limit)):
        yield _Harness()


def _user() -> TokenUser:
    return TokenUser(user_id=9, user_uuid="u", jti="j", role_name=RoleName.USER, active_modules=[])


def _disconnect_code(client: TestClient) -> int:
    with pytest.raises(WebSocketDisconnect) as caught, client.websocket_connect("/chat/rooms/1/ws") as ws:
        ws.receive_text()
    return caught.value.code


@pytest.mark.unit
def test_chat_ws_given_no_access_cookie_will_close_1008_without_calling_auth_service(harness: _Harness) -> None:
    client = TestClient(harness.app)

    assert _disconnect_code(client) == status.WS_1008_POLICY_VIOLATION
    harness.auth_service.get_current_user.assert_not_awaited()


@pytest.mark.unit
def test_chat_ws_given_invalid_token_will_close_1008(harness: _Harness) -> None:
    harness.auth_service.get_current_user = AsyncMock(side_effect=AuthenticationError(message="bad"))
    client = TestClient(harness.app, cookies={"access_token": "bad-token"})

    assert _disconnect_code(client) == status.WS_1008_POLICY_VIOLATION
    harness.auth_service.get_current_user.assert_awaited_once_with("bad-token")


@pytest.mark.unit
def test_chat_ws_given_valid_cookie_will_pass_token_to_auth_and_reach_room_authorization(harness: _Harness) -> None:
    """Cookie 內的 token 確實由 Starlette 解析並交給 AuthService，驗證通過後才進入聊天室授權。"""
    harness.auth_service.get_current_user = AsyncMock(return_value=_user())
    harness.room_service.authorize_and_join = AsyncMock(side_effect=ChatRoomBannedError())
    client = TestClient(harness.app, cookies={"access_token": "good-token"})

    assert _disconnect_code(client) == CHAT_WS_CLOSE_BANNED
    harness.auth_service.get_current_user.assert_awaited_once_with("good-token")
    harness.room_service.authorize_and_join.assert_awaited_once()
