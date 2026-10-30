import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from loguru import logger
from starlette.websockets import WebSocket

_SEND_TIMEOUT_SECONDS = 5
"""單一連線 send_text 的上限：慢速或半開的 client 不得拖住整批廣播（Subscriber 每個 worker 序列分派）。"""

RecipientGuard = Callable[[str, set[int]], Awaitable[set[int]]]
"""投遞前重驗：傳入 (room, 這個 room 內本 worker 連線的 user_id 集合)，回傳目前仍有權收訊的 user_id 子集。"""


@dataclass(frozen=True, slots=True)
class _ConnectionMeta:
    room: str
    ip: str
    user_id: int | None


class ConnectionManager:
    """單一 worker process 記憶體內的 WebSocket 連線清單，依 room、來源 IP、（可選）使用者身份分組。

    這是 note_comment_ws／chat_room_ws 兩邊 WS endpoint 共用的「hub」，整個 app 只有一個
    instance（見檔案最底 connection_manager = ConnectionManager()），透過 ConnectionManagerDep
    注入給每個 request／連線使用，大家操作的都是同一份記憶體資料。

    關鍵限制：這份清單只活在「這個 worker process 的記憶體」裡。如果你用多個 worker
    process 跑（例如 uvicorn --workers 4），四個 process 各自有一份獨立的 ConnectionManager，
    A worker 收到的留言事件不會自動出現在 B worker 手上的連線裡。這就是為什麼還需要
    RealtimeSubscriber（見 subscriber.py）透過 Redis Pub/Sub 把事件「廣播給所有 worker」，
    每個 worker 收到後再各自呼叫這裡的 broadcast_local() 推給自己手上的連線。

    IP 分組僅用於 can_connect() 的容量檢查（防止單一來源佔用過多連線），
    推播只看 room，不會因為 IP 分組而改變推播範圍。
    user_id 為選填：免登入場景（例如公開留言 WS）不提供即可，僅在需要「依使用者強制斷線」
    （例如聊天室踢人）時才需要傳入。
    """

    def __init__(self) -> None:
        # 三份索引都指向同一批 WebSocket 物件，只是分組方式不同：
        # _rooms 用於推播（誰該收到這個 room 的訊息）、
        # _by_ip 用於 can_connect() 的單一來源連線數上限、
        # _by_user 用於 disconnect_user()（依使用者身份強制踢人，例如聊天室封鎖）。
        self._rooms: dict[str, set[WebSocket]] = {}
        self._by_ip: dict[str, set[WebSocket]] = {}
        self._by_user: dict[tuple[str, int], set[WebSocket]] = {}
        self._meta: dict[WebSocket, _ConnectionMeta] = {}

    def can_connect(self, room: str, ip: str, *, max_per_room: int, max_per_ip: int) -> bool:
        """連線登記前的容量檢查；防止單一 room 或單一 IP 佔用過多連線耗盡資源。
        呼叫時機：note_comment_ws／chat_room_ws 在 accept() + 業務驗證後、真正 connect() 前先問一次。"""
        if len(self._rooms.get(room, ())) >= max_per_room:
            return False
        return len(self._by_ip.get(ip, ())) < max_per_ip

    def connect(self, room: str, ip: str, websocket: WebSocket, *, user_id: int | None = None) -> None:
        """把這條已經 accept() 過的 WebSocket 正式登記進三份索引，並記一份 _meta 供 disconnect() 反查。"""
        self._rooms.setdefault(room, set()).add(websocket)
        self._by_ip.setdefault(ip, set()).add(websocket)
        if user_id is not None:
            self._by_user.setdefault((room, user_id), set()).add(websocket)
        self._meta[websocket] = _ConnectionMeta(room=room, ip=ip, user_id=user_id)

    def disconnect(self, websocket: WebSocket) -> None:
        """endpoint 的 finally 區塊一定要呼叫這個：把連線從三份索引全部移除，
        否則已經斷線的 WebSocket 物件會一直留在記憶體裡，變成洩漏、也會拉高 can_connect() 的計數。"""
        meta = self._meta.pop(websocket, None)
        if meta is None:
            return
        self._discard(self._rooms, meta.room, websocket)
        self._discard(self._by_ip, meta.ip, websocket)
        if meta.user_id is not None:
            self._discard(self._by_user, (meta.room, meta.user_id), websocket)

    async def broadcast_local(
        self,
        room: str,
        message: str,
        *,
        recipient_guard: RecipientGuard | None = None,
        revoked_close_code: int = 1008,
    ) -> None:
        """只推播給本 worker 手上、屬於這個 room 的連線；跨 worker 的傳遞由 RealtimeSubscriber 負責。
        這是整條推播鏈的最後一步：comment_service/comment_use_case 呼叫 publish_event() 發到 Redis
        → RealtimeSubscriber 在每個 worker 上收到 → 呼叫這裡把 message 真正 send_text() 給前端。

        提供 recipient_guard 時，有 user_id 的連線在投遞前會被重新驗證資格：不再有權的連線改以
        revoked_close_code 關閉、不收到這則訊息，避免撤權通知（Pub/Sub）遺失後舊連線持續收訊。
        驗證本身失敗時採 fail-closed：這則訊息不投遞，但不因暫時性錯誤斷開連線。"""
        sockets = list(self._rooms.get(room, ()))
        try:
            revoked = await self._find_revoked(room, sockets, recipient_guard)
        except Exception:
            logger.bind(room=room).exception("realtime 投遞前資格驗證失敗，本則訊息不投遞")
            return
        # 各連線的 send 是互相獨立的網路 I/O（不碰 DB session），並行投遞讓 N 條停滯連線總耗時約等於單一逾時。
        await asyncio.gather(
            *(
                self._close_revoked(ws, revoked_close_code) if ws in revoked else self._send_or_drop(ws, message)
                for ws in sockets
            )
        )

    async def _send_or_drop(self, websocket: WebSocket, message: str) -> None:
        try:
            async with asyncio.timeout(_SEND_TIMEOUT_SECONDS):
                await websocket.send_text(message)
        except Exception:  # noqa: BLE001 — 單一斷線或逾時的連線不該中斷整批推播
            self.disconnect(websocket)

    async def _find_revoked(
        self, room: str, sockets: list[WebSocket], recipient_guard: RecipientGuard | None
    ) -> set[WebSocket]:
        if recipient_guard is None:
            return set()
        user_ids = {meta.user_id for ws in sockets if (meta := self._meta.get(ws)) and meta.user_id is not None}
        if not user_ids:
            return set()
        allowed = await recipient_guard(room, user_ids)
        return {
            ws
            for ws in sockets
            if (meta := self._meta.get(ws)) and meta.user_id is not None and meta.user_id not in allowed
        }

    async def _close_revoked(self, websocket: WebSocket, code: int) -> None:
        with contextlib.suppress(Exception):
            await websocket.close(code=code)
        self.disconnect(websocket)

    async def disconnect_user(self, room: str, user_id: int, *, code: int) -> None:
        """強制中斷指定使用者在這個 room 內、本 worker 手上的所有連線（例如踢人）。
        目前只有 chat 用得到（note 留言 WS 免登入、沒有 user_id），由 RealtimeSubscriber
        收到 publish_force_disconnect() 發出的特殊事件後呼叫，見 subscriber.py。"""
        for websocket in list(self._by_user.get((room, user_id), ())):
            with contextlib.suppress(Exception):
                await websocket.close(code=code)
            self.disconnect(websocket)

    async def disconnect_room(self, room: str, *, code: int) -> None:
        """強制中斷這個 room 內、本 worker 手上的所有連線（例如房間被刪除）。"""
        for websocket in list(self._rooms.get(room, ())):
            with contextlib.suppress(Exception):
                await websocket.close(code=code)
            self.disconnect(websocket)

    @staticmethod
    def _discard[KeyType](index: dict[KeyType, set[WebSocket]], key: KeyType, websocket: WebSocket) -> None:
        connections = index.get(key)
        if connections is None:
            return
        connections.discard(websocket)
        if not connections:
            del index[key]


# App 級 singleton：整個 process 只建立這一個實例，模組被 import 的當下就建立好，
# 之後所有 request 透過 get_connection_manager()（providers/core.py）拿到的都是同一份。
connection_manager = ConnectionManager()
