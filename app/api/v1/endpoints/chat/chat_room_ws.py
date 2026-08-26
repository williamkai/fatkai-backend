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
from app.core.rate_limit import check_rate_limit
from app.core.realtime import publish_event
from app.core.request_ip import get_client_ip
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
    # Step 1／Handshake：跟 note_comment_ws 同一個理由，握手要先於任何業務驗證。
    # 先完成 handshake 再做業務驗證：uvicorn 在 accept() 前收到 websocket.close() 只會回一個
    # 通用 HTTP 403，自訂 close code 會被整個丟棄，瀏覽器端只看得到 code=1006（原因不明斷線），
    # 前端沒辦法區分密碼錯誤／被封鎖／其他錯誤。accept() 之後才 close() 才是真正帶 code 的關閉幀。
    await websocket.accept()

    # Step 2／流量保護：跟 note 版一樣的 rate limit 機制，只是換一組 bucket／設定值。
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

    # Step 3／身份驗證：跟 note 留言 WS 最大的不同——聊天室必須登入，這裡驗證 Cookie 帶的
    # access_token 並解出 current_user；note 版完全沒有這一步（留言 WS 免登入）。
    # `except A, B:` 是 PEP 758／Python 3.14 新語法（等同 except (A, B):），非 Python 2 殘留。
    try:
        current_user = await get_ws_current_user(websocket, auth_service)
    except AuthenticationError, TokenExpiredError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    # Step 4／房間層級授權：note 版只檢查「筆記存在且公開」，chat 版還要多檢查是否被封鎖、
    # 房間密碼是否正確，三種失敗各自對應不同的 close code，讓前端能分辨真正的失敗原因。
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

    # Step 5／房間容量檢查：跟 note 版邏輯相同，只是 channel 換成 chat_room_channel(room_id)。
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

    # Step 6／加入房間並標記在線：這裡是跟 note 版第二個明顯差異——chat_room_ws 把 user_id
    # 一併傳給 hub.connect()（note 版是免登入場景，不傳 user_id），讓之後 hub 可以依使用者
    # 身份強制踢人（disconnect_user）；同時把「這個使用者在線」寫進 Redis Hash 並推播在線人數。
    # _mark_online 失敗（例如 Redis 短暫中斷）只記錄警告、不中斷握手：成員資格已在
    # authorize_and_join 內 commit，DB 才是真相來源，在線人數統計只是盡力而為的旁路資訊，
    # 對稱於下方 finally 區塊裡 _mark_offline 已有的保護（見 Step 8 註解）。
    marked_online = await _try_mark_online(redis, channel, room_id, current_user.user_id)
    hub.connect(channel, ip, websocket, user_id=current_user.user_id)
    # 成員資格（authorize_and_join）此刻已確實 commit，前端在收到這個事件前不應打歷史訊息／
    # 成員清單這類要求「成員資格已存在」的 REST API（見 ChatEventType.JOINED 的說明）。
    await _send_joined(websocket)
    try:
        # Step 7／保持連線並「真正處理」前端傳來的內容：這是跟 note 版最根本的不同！
        # note_comment_ws 的 receive_text() 迴圈只是把連線卡住、完全不理會收到的內容
        # （留言是走另一支 REST API 送出的）；這裡的 receive_text() 收到的是聊天訊息本體，
        # 每收到一行就丟給 _handle_incoming_message() 驗證、寫入資料庫、再推播出去——
        # 也就是說，chat 這支 WS endpoint 同時扮演「接收前端訊息」跟「推播訊息」兩種角色，
        # note 那支只扮演「推播」，接收留言內容完全不經過 WS。
        while True:
            raw = await websocket.receive_text()
            await _handle_incoming_message(
                websocket, redis, message_service, notify_offline_members_use_case, current_user, room_id, raw
            )
    except WebSocketDisconnect:
        pass
    finally:
        # Step 8／清理：比 note 版多一步「標記離線」（因為 Step 6 有標記在線，需要對稱收尾），
        # 最後仍然跟 note 版一樣呼叫 hub.disconnect() 把連線從記憶體清單移除。
        # _mark_offline 若因 Redis 斷線等原因拋例外，仍必須執行 hub.disconnect()，否則這個
        # WebSocket 物件永遠留在單一 worker 的記憶體連線清單裡，造成洩漏且拉高 can_connect()
        # 的容量計數；失敗只記錄，不重新拋出（在線人數的暫時性不精確可接受，見 known-design）。
        # 只有在上線標記確實成功過時才遞減，避免 Redis 短暫失敗導致的「未曾 +1 卻執行 -1」
        # 把計數器打成負值（負值會讓仍在線的使用者被 _online_user_ids 誤判為離線）。
        try:
            await _try_mark_offline_if_needed(redis, channel, room_id, current_user.user_id, marked_online)
        finally:
            hub.disconnect(websocket)


async def _mark_online(redis: RedisDep, channel: str, room_id: int, user_id: int) -> None:
    """WS Step 6 呼叫：把「這個使用者在這個房間多了一條連線」寫進 Redis Hash（用 hincrby +1，
    同一使用者可能開多個分頁/裝置各自算一條），再推播最新在線人數／名單給房間內所有連線。"""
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


async def _try_mark_online(redis: RedisDep, channel: str, room_id: int, user_id: int) -> bool:
    """嘗試標記上線；失敗只記錄警告、不中斷握手，回傳是否成功，供下線時對稱判斷是否要遞減。"""
    try:
        await _mark_online(redis, channel, room_id, user_id)
    except Exception as error:
        logger.bind(
            room_id=room_id,
            user_id=user_id,
            redis_exception=type(error).__name__,
        ).warning("chat WS 上線標記失敗，仍會繼續建立連線")
        return False
    return True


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
    notify_offline_members_use_case: NotifyOfflineMembersUseCaseDep,
    current_user: TokenUser,
    room_id: int,
    raw: str,
) -> None:
    """Step 7 迴圈每收到一行 raw text 就呼叫這裡：依序做「發言頻率限制」→「JSON 格式驗證」→
    「呼叫 Service 寫入資料庫（內部會自己 publish_event() 推播訊息本體，不在這裡）」→
    「額外通知離線成員（Web Push，跟 WS 推播是兩條不同的路徑）」。
    前三步任何一步失敗都用 _send_error() 只回錯誤訊息給「這一條」連線，不會斷線、
    也不會影響其他人；跟 Step 1-6 驗證失敗會直接 close() 整條連線的處理方式不同。"""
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
        # send_message() 內部會寫資料庫並呼叫 publish_event()（見 chat_message_service.py），
        # 訊息本體是透過 Redis Pub/Sub → RealtimeSubscriber 廣播出去，不是這裡直接 send_text()。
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
    """直接對這一條 websocket send_text()，不經過 Redis／hub，因為錯誤只跟這條連線有關，
    不需要也不該廣播給房間內其他人。訊息信封格式跟 publish_event() 產生的一致（{event, data}），
    方便前端用同一套 parse 邏輯處理。"""
    payload = {"event": ChatEventType.ERROR.value, "data": {"message": message}}
    await websocket.send_text(json.dumps(payload))


async def _send_joined(websocket: WebSocket) -> None:
    """同樣是只送給這一條連線的訊息，不廣播；讓前端知道「握手/授權都通過了，可以開始動作」，
    避免前端在成員資格真正 commit 前就搶著打歷史訊息等 REST API（見上方呼叫處註解）。"""
    payload = {"event": ChatEventType.JOINED.value, "data": {}}
    await websocket.send_text(json.dumps(payload))
