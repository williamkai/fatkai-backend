from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.api.dependencies import CommentUseCaseDep, ConnectionManagerDep, RedisDep
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.exceptions.types import RateLimitError
from app.core.setup.rate_limit import check_rate_limit
from app.core.setup.request_ip import get_client_ip
from app.features.note.constants import note_comments_channel

# 留言即時推播；比照 note_comment 的讀取語意免登入，只驗證 note_id 為公開筆記；掛載於 /v1/notes

router = APIRouter()

_RATE_LIMIT = settings.RATE_LIMIT
_REALTIME = settings.REALTIME


@router.websocket("/{note_id}/ws")
async def note_comments_ws(
    websocket: WebSocket,
    note_id: int,
    use_case: CommentUseCaseDep,
    hub: ConnectionManagerDep,
    redis: RedisDep,
) -> None:
    # 先完成 handshake 再做業務驗證：uvicorn 在 accept() 前收到 websocket.close() 只會回一個
    # 通用 HTTP 403，自訂 close code 會被整個丟棄，瀏覽器端只看得到 code=1006（原因不明斷線）。
    # accept() 之後才 close() 才是真正帶 code 的關閉幀。
    await websocket.accept()

    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.note_comments_ws_connect_times,
            seconds=_RATE_LIMIT.note_comments_ws_connect_seconds,
            bucket="note_comments_ws_connect",
        )
    except RateLimitError:
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    try:
        await use_case.ensure_commentable_note(note_id)
    except NotFoundError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    room = note_comments_channel(note_id)
    ip = get_client_ip(websocket)
    if not hub.can_connect(
        room,
        ip,
        max_per_room=_REALTIME.max_connections_per_room,
        max_per_ip=_REALTIME.max_connections_per_ip,
    ):
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return

    hub.connect(room, ip, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(websocket)
