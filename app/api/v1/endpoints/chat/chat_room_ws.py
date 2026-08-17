import json
from typing import cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from loguru import logger
from pydantic import ValidationError

from app.api.dependencies import (
    AuthServiceDep,
    ChatMessageServiceDep,
    ChatRoomServiceDep,
    ConnectionManagerDep,
    NotifyOfflineMembersUseCaseDep,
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
    CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS,
    CHAT_WS_CLOSE_BANNED,
    CHAT_WS_CLOSE_PASSWORD_INCORRECT,
    ChatEventType,
    chat_room_channel,
    chat_room_online_members_key,
)
from app.features.chat.schemas.chat_message_schema import ChatMessageCreate, ChatMessageRead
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
    notify_offline_members_use_case: NotifyOfflineMembersUseCaseDep,
    password: str | None = None,
) -> None:
    # 先完成 handshake 再做業務驗證：uvicorn 在 accept() 前收到 websocket.close() 只會回一個
    # 通用 HTTP 403，自訂 close code 會被整個丟棄，瀏覽器端只看得到 code=1006（原因不明斷線），
    # 前端沒辦法區分密碼錯誤／被封鎖／其他錯誤。accept() 之後才 close() 才是真正帶 code 的關閉幀。
    await websocket.accept()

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

    await _mark_online(redis, channel, room_id, current_user.user_id)
    hub.connect(channel, ip, websocket, user_id=current_user.user_id)
    # 成員資格（authorize_and_join）此刻已確實 commit，前端在收到這個事件前不應打歷史訊息／
    # 成員清單這類要求「成員資格已存在」的 REST API（見 ChatEventType.JOINED 的說明）。
    await _send_joined(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            await _handle_incoming_message(
                websocket, redis, message_service, notify_offline_members_use_case, current_user, room_id, raw
            )
    except WebSocketDisconnect:
        pass
    finally:
        # _mark_offline 若因 Redis 斷線等原因拋例外，仍必須執行 hub.disconnect()，否則這個
        # WebSocket 物件永遠留在單一 worker 的記憶體連線清單裡，造成洩漏且拉高 can_connect()
        # 的容量計數；失敗只記錄，不重新拋出（在線人數的暫時性不精確可接受，見 known-design）。
        try:
            await _mark_offline(redis, channel, room_id, current_user.user_id)
        except Exception as error:
            logger.bind(
                room_id=room_id,
                user_id=current_user.user_id,
                redis_exception=type(error).__name__,
            ).warning("chat WS 下線標記失敗，連線仍會從記憶體清單移除")
        finally:
            hub.disconnect(websocket)


async def _mark_online(redis: RedisDep, channel: str, room_id: int, user_id: int) -> None:
    key = chat_room_online_members_key(room_id)
    await redis.hincrby(key, str(user_id), 1)
    # 滑動 TTL：只要這個房間仍有連線異動就會續命；完全沒有動靜的房間最終自然過期，
    # 避免 worker 異常中止時的殘值永久留存（見 known-design-decisions.md）。
    await redis.expire(key, CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS)
    await _publish_online_members(redis, channel, room_id)


async def _mark_offline(redis: RedisDep, channel: str, room_id: int, user_id: int) -> None:
    """只遞減連線數，刻意不刪除 Hash field：若在「遞減」與「刪除」這兩步之間，同一使用者
    剛好在另一個請求重新連線（hincrby +1），用遞減當下讀到的舊值判斷要不要刪除會有競態，
    把剛寫回的在線狀態整個誤刪。field 是否在線一律由讀取端（_online_user_ids）看目前值
    是否 > 0 決定，field 數量上限即為房間成員數，不會無界增長。"""
    key = chat_room_online_members_key(room_id)
    await redis.hincrby(key, str(user_id), -1)
    await redis.expire(key, CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS)
    await _publish_online_members(redis, channel, room_id)


async def _online_user_ids(redis: RedisDep, room_id: int) -> list[int]:
    raw = cast("dict[str, str]", await redis.hgetall(chat_room_online_members_key(room_id)))
    return [int(user_id) for user_id, value in raw.items() if int(value) > 0]


async def _publish_online_members(redis: RedisDep, channel: str, room_id: int) -> None:
    online_user_ids = await _online_user_ids(redis, room_id)
    await publish_event(
        redis,
        channel,
        ChatEventType.ONLINE_COUNT_CHANGED.value,
        ChatRoomOnlineCountChanged(online_count=len(online_user_ids), online_user_ids=online_user_ids),
    )


async def _handle_incoming_message(  # noqa: PLR0913
    websocket: WebSocket,
    redis: RedisDep,
    message_service: ChatMessageServiceDep,
    notify_offline_members_use_case: NotifyOfflineMembersUseCaseDep,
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
        message = await message_service.send_message(current_user, room_id, payload)
    except BusinessError as error:
        await _send_error(websocket, error.message)
        return

    await _notify_offline_members(notify_offline_members_use_case, room_id, current_user.user_id, message)


async def _notify_offline_members(
    use_case: NotifyOfflineMembersUseCaseDep, room_id: int, sender_user_id: int, message: ChatMessageRead
) -> None:
    """推播是聊天訊息送出後的附加效果，失敗（例如推播服務暫時不可用）不應影響訊息本身已經
    送出成功的結果，故獨立 try/except 只記錄警告，不往外拋。"""
    try:
        await use_case.execute(room_id, sender_user_id, message.display_name or "使用者", message.content or "")
    except Exception as error:
        logger.bind(room_id=room_id, exception=type(error).__name__).warning("聊天室離線推播發送失敗")


async def _send_error(websocket: WebSocket, message: str) -> None:
    payload = {"event": ChatEventType.ERROR.value, "data": {"message": message}}
    await websocket.send_text(json.dumps(payload))


async def _send_joined(websocket: WebSocket) -> None:
    payload = {"event": ChatEventType.JOINED.value, "data": {}}
    await websocket.send_text(json.dumps(payload))
