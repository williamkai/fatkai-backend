"""從 Request 解析真實客戶端 IP（支援 Cloudflare / 反向代理）。"""

from fastapi import Request


def get_client_ip(request: Request) -> str:
    """優先 CF-Connecting-IP（Cloudflare Tunnel），最後 request.client。"""
    cf = request.headers.get("CF-Connecting-IP")
    if cf:
        return cf.strip().split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"
