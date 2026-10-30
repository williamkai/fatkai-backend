import asyncio
import json
import re
from typing import cast

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError
from starlette.websockets import WebSocketState

from app.api.dependencies import (
    AuthServiceDep,
    ChatMessageServiceDep,
    ChatRoomServiceDep,
    ConnectionManagerDep,
    NotifyOfflineMembersUseCaseDep,
    RedisDep,
    get_ws_current_user,
    require_ws_origin,
)
from app.core.config import settings
from app.core.exceptions import (
    AccessDeniedError,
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
from app.core.rate_limit import check_rate_limit
from app.core.realtime import accept_websocket, publish_event
from app.core.request_ip import get_client_ip
from app.features.chat.constants import (
    CHAT_CLIENT_ID_MAX_LENGTH,
    CHAT_CLIENT_ID_PATTERN,
    CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS,
    CHAT_WS_CLOSE_BANNED,
    CHAT_WS_CLOSE_PASSWORD_INCORRECT,
    CHAT_WS_CLOSE_PASSWORD_LOCKED,
    CHAT_WS_SESSION_RECHECK_SECONDS,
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


# 握手前先過 Origin 白名單檢查
@router.websocket("/{room_id}/ws", dependencies=[Depends(require_ws_origin)])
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
    # 先完成握手，後續拒絕連線才能傳遞自訂 close code。
    # 客戶端在握手完成前就離開屬正常現象，安靜結束。
    if not await accept_websocket(websocket):
        return

    current_user = await _admit_connection(websocket, redis, room_service, auth_service, room_id, password)
    if current_user is None:
        return

    # 既有成員的握手只做唯讀查詢；進入長連線前先結束 transaction，別讓 connection 被 WS 佔住
    await room_service.release_transaction()
    await _run_room_connection(
        websocket,
        room_id,
        current_user,
        room_service,
        message_service,
        auth_service,
        hub,
        redis,
        notify_offline_members_use_case,
    )


async def _admit_connection(  # noqa: PLR0913
    websocket: WebSocket,
    redis: RedisDep,
    room_service: ChatRoomServiceDep,
    auth_service: AuthServiceDep,
    room_id: int,
    password: str | None,
) -> TokenUser | None:
    """握手後的准入檢查（限流 → 驗證身分 → 房間授權與加入）；任一步失敗就以對應 close code 關閉並回傳 None。"""
    current_user: TokenUser | None = None
    close_code: int
    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.chat_ws_connect_times,
            seconds=_RATE_LIMIT.chat_ws_connect_seconds,
            bucket="chat_ws_connect",
        )
        current_user = await get_ws_current_user(websocket, auth_service)
        await room_service.authorize_and_join(current_user, room_id, password)
        return current_user
    except RateLimitError, RedisUnavailableError:
        # 握手已 accept，全域 handler 只處理 HTTP，Redis 不可用也需在此明確關閉
        close_code = status.WS_1013_TRY_AGAIN_LATER
    except AuthenticationError, TokenExpiredError, NotFoundError:
        close_code = status.WS_1008_POLICY_VIOLATION
    except ChatRoomBannedError:
        close_code = CHAT_WS_CLOSE_BANNED
    except ChatRoomPasswordLockedError:
        close_code = CHAT_WS_CLOSE_PASSWORD_LOCKED
    except ChatRoomPasswordError:
        close_code = CHAT_WS_CLOSE_PASSWORD_INCORRECT
    await websocket.close(code=close_code)
    return None


async def _run_room_connection(  # noqa: PLR0913
    websocket: WebSocket,
    room_id: int,
    current_user: TokenUser,
    room_service: ChatRoomServiceDep,
    message_service: ChatMessageServiceDep,
    auth_service: AuthServiceDep,
    hub: ConnectionManagerDep,
    redis: RedisDep,
    notify_offline_members_use_case: NotifyOfflineMembersUseCaseDep,
) -> None:
    ip = get_client_ip(websocket)
    channel = chat_room_channel(room_id)
    if not _hub_has_capacity(hub, channel, ip):
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    marked_online = await _try_mark_online(redis, channel, room_id, current_user.user_id)
    session_watcher = asyncio.create_task(_watch_session(websocket, auth_service, current_user))
    try:
        # 上面已 await Redis Presence，其間可能有其他握手登記；登記前同步重檢，避免超過上限
        if not _hub_has_capacity(hub, channel, ip):
            await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
            return
        hub.connect(channel, ip, websocket, user_id=current_user.user_id)
        await _send_joined(websocket)
        keep_open = True
        while keep_open:
            raw = await websocket.receive_text()
            keep_open = await _handle_incoming_message(
                websocket,
                redis,
                message_service,
                auth_service,
                notify_offline_members_use_case,
                current_user,
                room_id,
                raw,
            )
            # 每個 frame 處理完（含錯誤分支與離線推播）就結束 transaction，等下一個 frame 時不佔 connection
            await room_service.release_transaction()
    except WebSocketDisconnect:
        pass
    finally:
        session_watcher.cancel()
        try:
            await _try_mark_offline_if_needed(redis, channel, room_id, current_user.user_id, marked_online)
        finally:
            hub.disconnect(websocket)


def _hub_has_capacity(hub: ConnectionManagerDep, channel: str, ip: str) -> bool:
    return hub.can_connect(
        channel,
        ip,
        max_per_room=_REALTIME.max_connections_per_room,
        max_per_ip=_REALTIME.max_connections_per_ip,
    )


async def _mark_offline(redis: RedisDep, channel: str, room_id: int, user_id: int) -> None:
    """只遞減連線數，刻意不刪除 Hash field：若在「遞減」與「刪除」這兩步之間，同一使用者
    剛好在另一個請求重新連線（hincrby +1），用遞減當下讀到的舊值判斷要不要刪除會有競態，
    把剛寫回的在線狀態整個誤刪。field 是否在線一律由讀取端（_online_user_ids）看目前值
    是否 > 0 決定，field 數量上限即為房間成員數，不會無界增長。"""
    key = chat_room_online_members_key(room_id)
    await redis.hincrby(key, str(user_id), -1)
    await redis.expire(key, CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS)
    await _publish_online_members(redis, channel, room_id)


async def _watch_session(websocket: WebSocket, auth_service: AuthServiceDep, current_user: TokenUser) -> None:
    """閒置連線的撤銷重驗：登出（JTI 黑名單）或權限變更（epoch）後，最慢在下一個檢查週期關閉連線，
    不必等到使用者下次發言才發現。主要查 Redis；epoch 快取 miss 時改用短命獨立 DB Session
    （assert_session_not_revoked_detached），不碰請求共用的 Session，避免與收訊息並行使用同一個
    Session 或占住連線。憑證已撤銷以 1008 關閉；Redis 暫時不可用或其他非預期例外只記錄並下輪重試，
    不誤斷合法連線也不讓本任務靜默結束。連線結束時由呼叫端取消本任務。"""
    while True:
        await asyncio.sleep(CHAT_WS_SESSION_RECHECK_SECONDS)
        try:
            await auth_service.assert_session_not_revoked_detached(current_user)
        except AuthenticationError, TokenExpiredError:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        except RedisUnavailableError:
            logger.bind(user_id=current_user.user_id).warning("chat WS 撤銷重驗暫時失敗，下輪重試")
        except Exception as error:  # noqa: BLE001 - CancelledError 為 BaseException，不會被攔；其餘非預期例外下輪重試
            # 只記例外類型：永久性錯誤（程式 bug）才能與暫時性錯誤區分，又不把 SQL 參數等內容寫進 log
            logger.bind(user_id=current_user.user_id, exception_type=type(error).__name__).error(
                "chat WS 撤銷重驗發生非預期錯誤，下輪重試"
            )


async def _try_mark_online(redis: RedisDep, channel: str, room_id: int, user_id: int) -> bool:
    """嘗試標記上線；回傳「計數器是否已 +1」，供下線時對稱遞減。

    用 hincrby +1 記「這個使用者在這個房間多了一條連線」（同一使用者多分頁／裝置各算一條）。
    +1 成功後的 EXPIRE、推播失敗只記警告、仍視為已標記，否則斷線時不會 -1 而永遠顯示在線；
    +1 成功後被取消時先補償 -1 再讓取消往外傳。TTL 為滑動式：房間有連線異動就續命，
    完全沒有動靜的房間最終自然過期（見 known-design-decisions.md）。"""
    key = chat_room_online_members_key(room_id)
    try:
        await redis.hincrby(key, str(user_id), 1)
    except Exception as error:
        _log_presence_failure(error, room_id, user_id, "chat WS 上線標記失敗，仍會繼續建立連線")
        return False
    try:
        await redis.expire(key, CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS)
        await _publish_online_members(redis, channel, room_id)
    except asyncio.CancelledError:
        await asyncio.shield(_try_mark_offline_if_needed(redis, channel, room_id, user_id, True))
        raise
    except Exception as error:
        _log_presence_failure(
            error, room_id, user_id, "chat WS 上線後續（TTL／推播）失敗，計數器已遞增，仍會繼續建立連線"
        )
    return True


def _log_presence_failure(error: Exception, room_id: int, user_id: int, message: str) -> None:
    logger.bind(room_id=room_id, user_id=user_id, redis_exception=type(error).__name__).warning(message)


async def _try_mark_offline_if_needed(
    redis: RedisDep, channel: str, room_id: int, user_id: int, marked_online: bool
) -> None:
    """只有在上線標記確實成功過時才嘗試標記離線，避免計數器被打成負值；失敗只記錄警告。"""
    if not marked_online:
        return
    try:
        await _mark_offline(redis, channel, room_id, user_id)
    except Exception as error:
        logger.bind(
            room_id=room_id,
            user_id=user_id,
            redis_exception=type(error).__name__,
        ).warning("chat WS 下線標記失敗，連線仍會從記憶體清單移除")


async def _online_user_ids(redis: RedisDep, room_id: int) -> list[int]:
    """讀取端：不管 Hash 裡的計數怎麼變動過，一律以「目前值 > 0」判定是否在線（見 _mark_offline
    docstring 說明為何用這個判斷方式，而不是看 field 存不存在）。"""
    raw = cast("dict[str, str]", await redis.hgetall(chat_room_online_members_key(room_id)))
    return [int(user_id) for user_id, value in raw.items() if int(value) > 0]


async def _publish_online_members(redis: RedisDep, channel: str, room_id: int) -> None:
    """這裡是 chat 特有的另一個 publish_event() 呼叫點：跟真正的聊天訊息推播（見
    chat_message_service.py）走同一條 Redis Pub/Sub → RealtimeSubscriber → 前端的路徑，
    只是這裡推播的是「在線人數變化」而不是訊息內容。"""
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
    auth_service: AuthServiceDep,
    notify_offline_members_use_case: NotifyOfflineMembersUseCaseDep,
    current_user: TokenUser,
    room_id: int,
    raw: str,
) -> bool:
    """每收到一行 raw text 就依序做「發言頻率限制」→「JSON 格式驗證」→
    「重驗憑證撤銷並呼叫 Service 寫入資料庫（內部會自己 publish_event() 推播訊息本體，不在這裡）」→
    「額外通知離線成員（Web Push，跟 WS 推播是兩條不同的路徑）」。
    一般錯誤用 _send_error() 只回給「這一條」連線、不斷線；憑證已撤銷、已被移出或房間已刪除
    則直接 close() 並回傳 False 讓呼叫端結束收訊迴圈。"""
    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.chat_message_send_times,
            seconds=_RATE_LIMIT.chat_message_send_seconds,
            bucket="chat_message_send",
        )
    except RateLimitError:
        # 限流發生在解析之前，用寬鬆方式取出 client_id，讓前端知道是哪一次送出被拒絕
        await _send_error(websocket, "發言太快，請稍後再試", client_id=_peek_client_id(raw))
        return True

    try:
        payload = ChatMessageCreate.model_validate_json(raw)
    except ValidationError:
        await _send_error(websocket, "訊息格式錯誤", client_id=_peek_client_id(raw))
        return True

    message = await _send_message_or_close(websocket, message_service, auth_service, current_user, room_id, payload)
    if message is None:
        return websocket.client_state != WebSocketState.DISCONNECTED
    if payload.client_id is not None:
        await _send_ack(websocket, payload.client_id)
    await _notify_offline_members(notify_offline_members_use_case, room_id, current_user.user_id, message)
    return True


async def _send_message_or_close(  # noqa: PLR0913
    websocket: WebSocket,
    message_service: ChatMessageServiceDep,
    auth_service: AuthServiceDep,
    current_user: TokenUser,
    room_id: int,
    payload: ChatMessageCreate,
) -> ChatMessageRead | None:
    """寫入前重驗 Token 撤銷（握手後登出或權限變更須立即生效），再寫入訊息。
    send_message() 內部會寫資料庫並呼叫 publish_event()（見 chat_message_service.py）。
    回傳 None 代表未寫入；連線是否已關閉由呼叫端依 client_state 判斷。
    資料庫錯誤（含逾時）只回 error 事件、連線不斷。"""
    try:
        await auth_service.assert_session_not_revoked(current_user)
        return await message_service.send_message(current_user, room_id, payload)
    except AuthenticationError, TokenExpiredError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
    except AccessDeniedError:
        await websocket.close(code=CHAT_WS_CLOSE_BANNED)
    except NotFoundError:
        await websocket.close(code=status.WS_1001_GOING_AWAY)
    except RedisUnavailableError:
        await _send_error(websocket, "暫時無法發送訊息，請稍後再試", client_id=payload.client_id)
    except BusinessError as error:
        await _send_error(websocket, error.message, client_id=payload.client_id)
    except (DatabaseError, DBAPIError) as error:
        # 含 lock_timeout／statement_timeout 逾時；只回錯誤給這條連線、不斷線。
        # 失敗的 transaction 由呼叫端每個 frame 後的 release_transaction()（rollback）收尾。
        # 只記例外類型（逾時與其他資料庫錯誤可區分）；不記完整例外，避免 SQL 參數帶出訊息內容。
        logger.bind(user_id=current_user.user_id, exception_type=type(error).__name__).warning(
            "chat WS 寫入訊息遇資料庫錯誤"
        )
        await _send_error(websocket, "暫時無法發送訊息，請稍後再試", client_id=payload.client_id)
    return None


async def _notify_offline_members(
    use_case: NotifyOfflineMembersUseCaseDep, room_id: int, sender_user_id: int, message: ChatMessageRead
) -> None:
    """推播是聊天訊息送出後的附加效果，失敗（例如推播服務暫時不可用）不應影響訊息本身已經
    送出成功的結果，故獨立 try/except 只記錄警告，不往外拋。"""
    try:
        await use_case.execute(room_id, sender_user_id, message.display_name or "使用者", message.content or "")
    except Exception as error:
        logger.bind(room_id=room_id, exception=type(error).__name__).warning("聊天室離線推播發送失敗")


async def _send_error(websocket: WebSocket, message: str, *, client_id: str | None = None) -> None:
    """直接對這一條 websocket send_text()，不經過 Redis／hub，因為錯誤只跟這條連線有關，
    不需要也不該廣播給房間內其他人。訊息信封格式跟 publish_event() 產生的一致（{event, data}），
    方便前端用同一套 parse 邏輯處理。該次送出若帶有 client_id 則一併帶回，前端據此還原對應的草稿。"""
    data: dict[str, str] = {"message": message}
    if client_id is not None:
        data["client_id"] = client_id
    payload = {"event": ChatEventType.ERROR.value, "data": data}
    await websocket.send_text(json.dumps(payload))


async def _send_ack(websocket: WebSocket, client_id: str) -> None:
    """訊息已寫入後只回給送出者；與房間廣播的 message_created 互不依賴。"""
    payload = {"event": ChatEventType.MESSAGE_ACK.value, "data": {"client_id": client_id}}
    await websocket.send_text(json.dumps(payload))


def _peek_client_id(raw: str) -> str | None:
    """在完整驗證之前（限流、格式錯誤）盡力取出 client_id；格式不符一律視為沒有，不為此再拋錯。"""
    try:
        decoded = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(decoded, dict):
        return None
    client_id = decoded.get("client_id")
    if (
        isinstance(client_id, str)
        and 0 < len(client_id) <= CHAT_CLIENT_ID_MAX_LENGTH
        and re.fullmatch(CHAT_CLIENT_ID_PATTERN, client_id)
    ):
        return client_id
    return None


async def _send_joined(websocket: WebSocket) -> None:
    """同樣是只送給這一條連線的訊息，不廣播；讓前端知道「握手/授權都通過了，可以開始動作」，
    避免前端在成員資格真正 commit 前就搶著打歷史訊息等 REST API。"""
    payload = {"event": ChatEventType.JOINED.value, "data": {}}
    await websocket.send_text(json.dumps(payload))
