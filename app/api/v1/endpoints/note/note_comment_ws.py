from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status

from app.api.dependencies import CommentUseCaseDep, ConnectionManagerDep, RedisDep, require_ws_origin
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.exceptions.types import RateLimitError
from app.core.rate_limit import check_rate_limit
from app.core.realtime import accept_websocket
from app.core.request_ip import get_client_ip
from app.features.note.constants import note_comments_channel

# 留言即時推播；比照 note_comment 的讀取語意免登入，只驗證 note_id 為公開筆記；掛載於 /v1/notes

router = APIRouter()

_RATE_LIMIT = settings.RATE_LIMIT
_REALTIME = settings.REALTIME


# 握手前先過 Origin 白名單檢查
@router.websocket("/{note_id}/ws", dependencies=[Depends(require_ws_origin)])
async def note_comments_ws(
    websocket: WebSocket,
    note_id: int,
    use_case: CommentUseCaseDep,
    hub: ConnectionManagerDep,
    redis: RedisDep,
) -> None:
    # Step 1／Handshake：完成 WebSocket 交握，把這條 HTTP 連線升級成雙向、持續開啟的連線。
    # 為什麼要先 accept() 再做業務驗證：如果 close() 是在 accept() 之前呼叫的（也就是握手還沒
    # 完成、協定上都還是 HTTP、根本還不是 WebSocket 連線），uvicorn 就沒辦法送出真正的 WebSocket
    # Close Frame，只能回一個通用的 HTTP 403，自訂的 close code 會整個被丟掉，瀏覽器端只看得到
    # code=1006（原因不明斷線）。只有 accept() 完成、協定正式升級成 WS 之後才呼叫 close()，
    # 才能送出真正帶著明確 code 的 Close Frame，讓前端分辨得出斷線原因。
    # 客戶端在握手完成前就離開（切頁、重新整理、網路瞬斷）屬正常現象，安靜結束。
    if not await accept_websocket(websocket):
        return

    if not await _passes_admission_checks(websocket, note_id, use_case, redis):
        return
    # 檢查已結束：釋放唯讀 transaction，連線存活期間不佔用 DB connection。
    await use_case.release_transaction()
    await _hold_room_connection(websocket, note_id, hub)


# ─────────────────────────────────────────────────────────────────────────────


async def _passes_admission_checks(
    websocket: WebSocket,
    note_id: int,
    use_case: CommentUseCaseDep,
    redis: RedisDep,
) -> bool:
    """握手後的業務檢查；不通過時已用對應 close code 關閉連線並回傳 False。"""
    # Step 2／流量保護：握手後的第一項業務檢查，避免同一來源短時間內開太多連線。
    try:
        await check_rate_limit(
            websocket,
            redis,
            times=_RATE_LIMIT.note_comments_ws_connect_times,
            seconds=_RATE_LIMIT.note_comments_ws_connect_seconds,
            bucket="note_comments_ws_connect",
        )
    except RateLimitError:
        # 超過限制：1013（Try Again Later）明確告知前端「稍後再試」，別誤判成單純斷線。
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return False

    # Step 3／業務驗證：確認這篇筆記存在且允許留言（免登入，語意比照公開留言的讀取權限）。
    try:
        await use_case.ensure_commentable_note(note_id)
    except NotFoundError:
        # note_id 不存在或不可留言：1008（Policy Violation）表示「你不該連這個房間」。
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return False

    return True


async def _hold_room_connection(websocket: WebSocket, note_id: int, hub: ConnectionManagerDep) -> None:
    """通過業務檢查後登記進房間並保持連線，直到前端斷線。"""
    # Step 4／房間容量檢查：note_comments_channel(note_id) 是這篇筆記專屬的推播頻道（房間）；
    # 檢查同一房間、同一 IP 是否已超過連線數上限，避免單一使用者或單一筆記耗盡連線資源。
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

    # Step 5／加入房間：所有檢查通過，把這條連線登記進 ConnectionManager（hub）。
    # 之後其他地方（comment_service 建立/編輯/刪除留言時）會透過 hub 把事件廣播給房間內所有連線；
    # 「加入房間」和「收留言內容」是兩件事，這支 endpoint 本身不負責處理留言的寫入。
    hub.connect(room, ip, websocket)
    try:
        # Step 6／保持連線存活：這個迴圈不是在等前端傳留言，而是單純卡住這條 coroutine，
        # 讓連線持續開著，直到前端斷線（或網路中斷）觸發 WebSocketDisconnect 為止。
        # 真正的留言推播是從別的路徑主動 push 過來的：comment_service -> Redis pub/sub -> hub。
        # 此端點不接受任何客戶端訊息；收到任何 frame 即以 policy violation 關閉，避免免登入來源反覆送資料。
        await websocket.receive_text()
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
    except WebSocketDisconnect:
        # 前端關閉分頁、切換頁面或網路中斷都會走到這裡，屬於正常結束，不算例外狀況。
        pass
    finally:
        # Step 7／清理：不論正常斷線或例外，都要把連線從房間名單移除，避免 hub 累積殭屍連線。
        hub.disconnect(websocket)
