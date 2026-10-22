from fastapi import WebSocket, WebSocketException, status

from app.core.config import settings


def _origin_allowed(origin: str | None) -> bool:
    """比對 Origin 是否在 BACKEND_CORS_ORIGINS 白名單。

    白名單為空或含 "*" 僅可能出現在非 production（production 啟動時已由設定驗證擋下），
    此時視為未啟用 Origin 檢查，讓本機開發與測試不必帶 Origin。
    """
    allowed = [str(item).strip().rstrip("/") for item in settings.BACKEND_CORS_ORIGINS]
    if not allowed or "*" in allowed:
        return True
    if not origin:
        return False
    return origin.strip().rstrip("/") in allowed


async def require_ws_origin(websocket: WebSocket) -> None:
    """WebSocket 握手前的 Origin 白名單檢查（防 Cross-Site WebSocket Hijacking）。

    瀏覽器的 WS 握手會自動帶 Cookie 且不受 CORS 限制，須自行驗證 Origin。
    在 accept() 之前拋 WebSocketException，伺服器會直接拒絕握手（HTTP 403），不建立連線。
    """
    if not _origin_allowed(websocket.headers.get("origin")):
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="Origin 不被允許")
