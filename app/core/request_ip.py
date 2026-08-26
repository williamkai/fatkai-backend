"""從 Request／WebSocket 解析真實客戶端 IP（支援 Cloudflare / 反向代理）。"""

from starlette.requests import HTTPConnection

from app.core.config import settings


def get_client_ip(connection: HTTPConnection) -> str:
    """
    解析客戶端真實 IP。

    `HTTPConnection` 是 `Request` 與 `WebSocket` 的共同基底類別，兩者皆可直接傳入
    （WebSocket route 無法透過 `Depends()` 注入 `Request` 型別依賴，需在 handler 內手動呼叫）。

    當 `TRUST_CLOUDFLARE_IP=true` 時優先讀取 CF-Connecting-IP（Cloudflare Tunnel 專用）。
    預設不信任此 header，防止攻擊者偽造 IP 繞過速率限制。
    """
    if settings.TRUST_CLOUDFLARE_IP:
        cf = connection.headers.get("CF-Connecting-IP")
        if cf:
            return cf.strip().split(",")[0].strip()
    if connection.client:
        return connection.client.host
    return "unknown"
