import contextlib
from dataclasses import dataclass

from starlette.websockets import WebSocket


@dataclass(frozen=True, slots=True)
class _ConnectionMeta:
    room: str
    ip: str
    user_id: int | None


class ConnectionManager:
    """單一 worker process 記憶體內的 WebSocket 連線清單，依 room、來源 IP、（可選）使用者身份分組。

    IP 分組僅用於 can_connect() 的容量檢查（防止單一來源佔用過多連線），
    推播只看 room，不會因為 IP 分組而改變推播範圍。
    user_id 為選填：免登入場景（例如公開留言 WS）不提供即可，僅在需要「依使用者強制斷線」
    （例如聊天室踢人）時才需要傳入。
    """

    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = {}
        self._by_ip: dict[str, set[WebSocket]] = {}
        self._by_user: dict[tuple[str, int], set[WebSocket]] = {}
        self._meta: dict[WebSocket, _ConnectionMeta] = {}

    def can_connect(self, room: str, ip: str, *, max_per_room: int, max_per_ip: int) -> bool:
        """連線登記前的容量檢查；防止單一 room 或單一 IP 佔用過多連線耗盡資源。"""
        if len(self._rooms.get(room, ())) >= max_per_room:
            return False
        return len(self._by_ip.get(ip, ())) < max_per_ip

    def connect(self, room: str, ip: str, websocket: WebSocket, *, user_id: int | None = None) -> None:
        self._rooms.setdefault(room, set()).add(websocket)
        self._by_ip.setdefault(ip, set()).add(websocket)
        if user_id is not None:
            self._by_user.setdefault((room, user_id), set()).add(websocket)
        self._meta[websocket] = _ConnectionMeta(room=room, ip=ip, user_id=user_id)

    def disconnect(self, websocket: WebSocket) -> None:
        meta = self._meta.pop(websocket, None)
        if meta is None:
            return
        self._discard(self._rooms, meta.room, websocket)
        self._discard(self._by_ip, meta.ip, websocket)
        if meta.user_id is not None:
            self._discard(self._by_user, (meta.room, meta.user_id), websocket)

    async def broadcast_local(self, room: str, message: str) -> None:
        """只推播給本 worker 手上、屬於這個 room 的連線；跨 worker 的傳遞由 RealtimeSubscriber 負責。"""
        for websocket in list(self._rooms.get(room, ())):
            try:
                await websocket.send_text(message)
            except Exception:  # noqa: BLE001 — 單一斷線的連線不該中斷整批推播
                self.disconnect(websocket)

    async def disconnect_user(self, room: str, user_id: int, *, code: int) -> None:
        """強制中斷指定使用者在這個 room 內、本 worker 手上的所有連線（例如踢人）。"""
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


connection_manager = ConnectionManager()
