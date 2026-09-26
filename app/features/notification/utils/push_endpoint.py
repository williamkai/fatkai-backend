"""推播訂閱 endpoint 驗證（無 DB）。"""

from urllib.parse import urlsplit

from app.features.notification.constants import PUSH_SERVICE_HOST_SUFFIXES

_HTTPS_DEFAULT_PORT = 443


def is_allowed_push_endpoint(endpoint: str) -> bool:
    """僅允許 https、預設埠、無帳密且主機屬於已知 Web Push 服務網域的 endpoint。"""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username is not None or parts.password is not None:
        return False
    if port not in (None, _HTTPS_DEFAULT_PORT):
        return False
    host = (parts.hostname or "").rstrip(".").lower()
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in PUSH_SERVICE_HOST_SUFFIXES)
