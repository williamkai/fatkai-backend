"""代理鏈到客戶端 IP 的端到端來源路徑（R-118）：Uvicorn ProxyHeadersMiddleware → get_client_ip。

限流 key、Turnstile `remote_ip` 與 WebSocket 限流都只經 `get_client_ip`，所以固定這一條路徑即可。
政策（known-design Q-034）：正式站 `TRUST_CLOUDFLARE_IP=true`，只經 Cloudflare Tunnel 進入，
取用 Cloudflare 覆寫的 `CF-Connecting-IP`；`X-Forwarded-For` 可被客戶端附帶，不可作為正式站判斷依據。
"""

from typing import Any
from unittest.mock import patch

import pytest
from starlette.requests import HTTPConnection
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.request_ip import get_client_ip

_NGINX_PEER = "172.18.0.5"
_REAL_IP = "203.0.113.9"
_FORGED_IP = "198.51.100.7"


async def _scope_after_proxy_middleware(headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    """跑過 entrypoint.sh 同樣設定（--proxy-headers --forwarded-allow-ips='*'）的 middleware，回傳最終 scope。"""
    captured: dict[str, Any] = {}

    async def app(scope: dict[str, Any], _receive: object, _send: object) -> None:
        captured.update(scope)

    middleware = ProxyHeadersMiddleware(app, trusted_hosts="*")  # type: ignore[arg-type]
    scope = {"type": "http", "client": (_NGINX_PEER, 40000), "headers": headers, "scheme": "http"}
    await middleware(scope, None, None)  # type: ignore[arg-type]
    return captured


def _client_ip(scope: dict[str, Any], *, trust_cloudflare: bool) -> str:
    with patch("app.core.request_ip.settings") as settings:
        settings.TRUST_CLOUDFLARE_IP = trust_cloudflare
        return get_client_ip(HTTPConnection(scope))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_client_ip_given_cloudflare_trusted_will_use_cf_connecting_ip_even_if_xff_is_forged() -> None:
    """正式站設定：Cloudflare 覆寫的 CF-Connecting-IP 優先，客戶端自帶的 XFF 偽造值不影響。"""
    scope = await _scope_after_proxy_middleware(
        [
            (b"x-forwarded-for", f"{_FORGED_IP}, {_NGINX_PEER}".encode()),
            (b"cf-connecting-ip", _REAL_IP.encode()),
        ]
    )

    assert _client_ip(scope, trust_cloudflare=True) == _REAL_IP


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_client_ip_given_cloudflare_not_trusted_will_ignore_cf_connecting_ip_header() -> None:
    """預設（開發／未經 Cloudflare）：不信任可由客戶端偽造的 CF-Connecting-IP，改用連線層位址。"""
    scope = await _scope_after_proxy_middleware(
        [(b"x-forwarded-for", _NGINX_PEER.encode()), (b"cf-connecting-ip", _FORGED_IP.encode())]
    )

    assert _client_ip(scope, trust_cloudflare=False) == _NGINX_PEER


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_client_ip_given_cf_header_missing_will_fall_back_to_proxy_resolved_address() -> None:
    scope = await _scope_after_proxy_middleware([(b"x-forwarded-for", _REAL_IP.encode())])

    assert _client_ip(scope, trust_cloudflare=True) == _REAL_IP


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_client_ip_given_cf_header_is_comma_list_will_take_first_entry() -> None:
    scope = await _scope_after_proxy_middleware([(b"cf-connecting-ip", f" {_REAL_IP} , 10.0.0.1".encode())])

    assert _client_ip(scope, trust_cloudflare=True) == _REAL_IP


@pytest.mark.unit
def test_get_client_ip_given_no_client_address_will_return_unknown() -> None:
    scope = {"type": "http", "client": None, "headers": []}

    assert _client_ip(scope, trust_cloudflare=False) == "unknown"
