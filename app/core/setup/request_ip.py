"""從 Request 解析真實客戶端 IP（支援 Cloudflare / 反向代理）。"""

from fastapi import Request

from app.core.config import settings


def get_client_ip(request: Request) -> str:
    """
    解析客戶端真實 IP。

    當 `TRUST_CLOUDFLARE_IP=true` 時優先讀取 CF-Connecting-IP（Cloudflare Tunnel 專用）。
    預設不信任此 header，防止攻擊者偽造 IP 繞過速率限制。
    """
    if settings.TRUST_CLOUDFLARE_IP:
        cf = request.headers.get("CF-Connecting-IP")
        if cf:
            return cf.strip().split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"
