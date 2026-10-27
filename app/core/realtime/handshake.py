from fastapi import WebSocket
from uvicorn.protocols.utils import ClientDisconnected


async def accept_websocket(websocket: WebSocket) -> bool:
    """完成 WebSocket 握手；客戶端在握手完成前已離開則回傳 False，呼叫端直接結束即可。

    Starlette 只在連線已 CONNECTED 時才把 OSError 轉成 WebSocketDisconnect，accept() 階段不轉換，
    uvicorn 的 ClientDisconnected（OSError 子類）會原樣冒出並被 Sentry 當成未處理錯誤。
    快速切頁、重新整理或網路瞬斷都屬正常現象，不是程式錯誤，這裡安靜吞掉。
    """
    try:
        await websocket.accept()
    except ClientDisconnected:
        return False
    return True
