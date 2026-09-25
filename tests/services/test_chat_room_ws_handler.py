"""chat_room_ws 單則訊息處理單元測試：寫入前重驗撤銷（M-B17-01）與例外分流（L-B17-01）。"""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi import WebSocket, status

from app.api.v1.endpoints.chat.chat_room_ws import _send_message_or_close
from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError, TokenExpiredError
from app.features.auth.services import AuthService
from app.features.chat.constants import CHAT_WS_CLOSE_BANNED
from app.features.chat.schemas.chat_message_schema import ChatMessageCreate
from app.features.chat.services import ChatMessageService
from app.shared.security import TokenUser

_ROOM_ID = 7


def _user() -> TokenUser:
    return TokenUser(user_id=1, user_uuid="u", jti="ws-jti", role_name="user", perm_epoch=1)


def _deps(
    *, revoke_error: Exception | None = None, send_error: Exception | None = None
) -> tuple[AsyncMock, AsyncMock, AsyncMock]:
    websocket = AsyncMock(spec=WebSocket)
    auth_service = AsyncMock(spec=AuthService)
    auth_service.assert_session_not_revoked = AsyncMock(side_effect=revoke_error)
    message_service = AsyncMock(spec=ChatMessageService)
    message_service.send_message = AsyncMock(side_effect=send_error)
    return websocket, auth_service, message_service


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_message_or_close_given_revoked_session_will_close_1008_without_writing() -> None:
    """M-B17-01：握手後停權或登出，下一則訊息不得寫入且以 1008 關閉連線。"""
    websocket, auth_service, message_service = _deps(revoke_error=TokenExpiredError(message="權限已變更"))

    result = await _send_message_or_close(
        websocket, message_service, auth_service, _user(), _ROOM_ID, ChatMessageCreate(content="hi")
    )

    assert result is None
    message_service.send_message.assert_not_awaited()
    websocket.close.assert_awaited_once_with(code=status.WS_1008_POLICY_VIOLATION)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (AccessDeniedError(message="您尚未加入此聊天室"), CHAT_WS_CLOSE_BANNED),
        (NotFoundError(message="找不到該聊天室"), status.WS_1001_GOING_AWAY),
    ],
)
async def test_send_message_or_close_given_banned_or_room_deleted_will_close_with_specific_code(
    error: Exception, expected_code: int
) -> None:
    """L-B17-01：被移出或房間已刪除時以對應 close code 關閉，例外不得漏出收訊迴圈。"""
    websocket, auth_service, message_service = _deps(send_error=error)

    result = await _send_message_or_close(
        websocket, message_service, auth_service, _user(), _ROOM_ID, ChatMessageCreate(content="hi")
    )

    assert result is None
    websocket.close.assert_awaited_once_with(code=expected_code)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_message_or_close_given_business_error_will_reply_error_and_keep_connection() -> None:
    """一般業務錯誤只回錯誤訊息給這條連線，不關閉。"""
    websocket, auth_service, message_service = _deps(send_error=BusinessError(message="請先設定暱稱才能發言"))

    result = await _send_message_or_close(
        websocket, message_service, auth_service, _user(), _ROOM_ID, ChatMessageCreate(content="hi")
    )

    assert result is None
    websocket.close.assert_not_awaited()
    assert json.loads(websocket.send_text.await_args.args[0])["data"]["message"] == "請先設定暱稱才能發言"
