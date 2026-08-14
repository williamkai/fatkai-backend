import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError

from app.api.dependencies import (
    AuthServiceDep,
    ChatMessageServiceDep,
    ChatRoomServiceDep,
    ConnectionManagerDep,
    RedisDep,
    get_ws_current_user,
)
from app.core.config import settings
from app.core.exceptions import (
    AuthenticationError,
    BusinessError,
    ChatRoomBannedError,
    ChatRoomPasswordError,
    NotFoundError,
    TokenExpiredError,
)
from app.core.exceptions.types import RateLimitError
from app.core.realtime import publish_event
from app.core.setup.rate_limit import check_rate_limit
from app.core.setup.request_ip import get_client_ip
from app.features.chat.constants import (
    CHAT_WS_CLOSE_BANNED,
    CHAT_WS_CLOSE_PASSWORD_INCORRECT,
    ChatEventType,
    chat_room_channel,
    chat_room_online_key,
)
from app.features.chat.schemas.chat_message_schema import ChatMessageCreate
from app.features.chat.schemas.chat_room_schema import ChatRoomOnlineCountChanged
from app.shared.security import TokenUser

# 聊天室即時收發；須登入，密碼每次連線都重新驗證；掛載於 /v1/chat/rooms

router = APIRouter()

_RATE_LIMIT = settings.RATE_LIMIT
_REALTIME = settings.REALTIME


@router.websocket("/{room_id}/ws")
async def chat_room_ws(  # noqa: PLR0913
    websocket: WebSocket,
    room_id: int,
    room_service: ChatRoomServiceDep,
    message_service: ChatMessageServiceDep,
    auth_service: AuthServiceDep,
    hub: ConnectionManagerDep,
    redis: RedisDep,
    password: str | None = None,
) -> None:
    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.chat_ws_connect_times,
            seconds=_RATE_LIMIT.chat_ws_connect_seconds,
            bucket="chat_ws_connect",
        )
    except RateLimitError:
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    try:
        current_user = await get_ws_current_user(websocket, auth_service)
    except AuthenticationError, TokenExpiredError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        await room_service.authorize_and_join(current_user, room_id, password)
    except NotFoundError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    except ChatRoomBannedError:
        await websocket.close(code=CHAT_WS_CLOSE_BANNED)
        return
    except ChatRoomPasswordError:
        await websocket.close(code=CHAT_WS_CLOSE_PASSWORD_INCORRECT)
        return

    ip = get_client_ip(websocket)
    channel = chat_room_channel(room_id)
    if not hub.can_connect(
        channel,
        ip,
        max_per_room=_REALTIME.max_connections_per_room,
        max_per_ip=_REALTIME.max_connections_per_ip,
    ):
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    await websocket.accept()
    online_count = await redis.incr(chat_room_online_key(room_id))
    await _publish_online_count(redis, channel, online_count)
    hub.connect(channel, ip, websocket, user_id=current_user.user_id)
    try:
        while True:
            raw = await websocket.receive_text()
            await _handle_incoming_message(websocket, redis, message_service, current_user, room_id, raw)
    except WebSocketDisconnect:
        pass
    finally:
        online_count = await redis.decr(chat_room_online_key(room_id))
        await _publish_online_count(redis, channel, online_count)
        hub.disconnect(websocket)


async def _publish_online_count(redis: RedisDep, channel: str, online_count: int) -> None:
    await publish_event(
        redis, channel, ChatEventType.ONLINE_COUNT_CHANGED.value, ChatRoomOnlineCountChanged(online_count=online_count)
    )


async def _handle_incoming_message(  # noqa: PLR0913
    websocket: WebSocket,
    redis: RedisDep,
    message_service: ChatMessageServiceDep,
    current_user: TokenUser,
    room_id: int,
    raw: str,
) -> None:
    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.chat_message_send_times,
            seconds=_RATE_LIMIT.chat_message_send_seconds,
            bucket="chat_message_send",
        )
    except RateLimitError:
        await _send_error(websocket, "發言太快，請稍後再試")
        return

    try:
        payload = ChatMessageCreate.model_validate_json(raw)
    except ValidationError:
        await _send_error(websocket, "訊息格式錯誤")
        return

    try:
        await message_service.send_message(current_user, room_id, payload)
    except BusinessError as error:
        await _send_error(websocket, error.message)


async def _send_error(websocket: WebSocket, message: str) -> None:
    payload = {"event": ChatEventType.ERROR.value, "data": {"message": message}}
    await websocket.send_text(json.dumps(payload))
