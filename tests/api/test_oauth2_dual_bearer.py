"""OAuth2DualBearer：Cookie 情境下換證訊號（無 access、有 refresh）。"""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.api.dependencies.auth import OAuth2DualBearer
from app.core.exceptions.types import AuthenticationError, TokenExpiredError


def _http_scope(*, cookie_header: str | None) -> dict:
    raw_headers: list[tuple[bytes, bytes]] = []
    if cookie_header is not None:
        raw_headers.append((b"cookie", cookie_header.encode("utf-8")))
    return {
        "type": "http",
        "asgi": {"spec_version": "2.3", "version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": raw_headers,
        "client": ("testclient", 50000),
        "server": ("test", 80),
    }


@pytest.mark.asyncio
async def test_only_refresh_cookie_raises_token_expired() -> None:
    """僅 refresh_token Cookie、無 access、無 Authorization → 前端應觸發換證。"""
    bearer = OAuth2DualBearer(auto_error=True)
    scope = _http_scope(cookie_header="refresh_token=rt_dummy_value")
    request = Request(scope)

    with pytest.raises(TokenExpiredError) as exc_info:
        await bearer(request)

    assert exc_info.value.code == "AUTH_TOKEN_EXPIRED"
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_no_cookie_no_header_raises_authentication() -> None:
    """無任何憑證 → AUTH_FAILED。"""
    bearer = OAuth2DualBearer(auto_error=True)
    request = Request(_http_scope(cookie_header=None))

    with pytest.raises(AuthenticationError) as exc_info:
        await bearer(request)

    assert exc_info.value.code == "AUTH_FAILED"


@pytest.mark.asyncio
async def test_access_cookie_takes_precedence_over_refresh() -> None:
    """同時有 access 與 refresh 時應回傳 access（不拋錯）。"""
    bearer = OAuth2DualBearer(auto_error=True)
    scope = _http_scope(cookie_header="access_token=at123; refresh_token=rt456")
    request = Request(scope)

    token = await bearer(request)
    assert token == "at123"
