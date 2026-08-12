from starlette.websockets import WebSocket


class ConnectionManager:
    """單一 worker process 記憶體內的 WebSocket 連線清單，依任意字串 room 分組。"""

    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = {}

    def connect(self, room: str, websocket: WebSocket) -> None:
        self._rooms.setdefault(room, set()).add(websocket)

    def disconnect(self, room: str, websocket: WebSocket) -> None:
        connections = self._rooms.get(room)
        if connections is None:
            return
        connections.discard(websocket)
        if not connections:
            del self._rooms[room]

    async def broadcast_local(self, room: str, message: str) -> None:
        """只推播給本 worker 手上、屬於這個 room 的連線；跨 worker 的傳遞由 RealtimeSubscriber 負責。"""
        for websocket in list(self._rooms.get(room, ())):
            try:
                await websocket.send_text(message)
            except Exception:  # noqa: BLE001 — 單一斷線的連線不該中斷整批推播
                self.disconnect(room, websocket)


connection_manager = ConnectionManager()
