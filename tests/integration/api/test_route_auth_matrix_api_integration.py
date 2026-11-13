"""路由層級的認證矩陣：新增端點漏掉 `CurrentUser`／`CurrentSuperUser` 時必須讓測試失敗。

以 OpenAPI 規格列舉所有 HTTP 路由（WebSocket 不在規格內，由 chat WS 握手測試涵蓋）：
- 免登入白名單是顯式清單；新增公開路由必須同時修改本檔。
- 其餘路由以匿名請求驗證回 401，`/v1/admin/*` 以一般 User 驗證回 403。
"""

from __future__ import annotations

import re

import pytest
from httpx import AsyncClient

from app.core.config import settings
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_V1 = settings.API_V1_STR
_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete"})

# 刻意免登入：登入／註冊／驗證信流程、公開筆記、約會邀請訪客端、公開檔案、Shop 公開瀏覽
_PUBLIC_ROUTES = frozenset(
    {
        ("POST", f"{_V1}/auth/login"),
        ("GET", f"{_V1}/auth/google/login"),
        ("POST", f"{_V1}/auth/google/callback"),
        ("POST", f"{_V1}/auth/complete-registration"),
        ("POST", f"{_V1}/auth/resend-verification"),
        ("POST", f"{_V1}/users/register"),
        ("GET", f"{_V1}/notes/public/"),
        ("GET", f"{_V1}/notes/public/guides"),
        ("GET", f"{_V1}/notes/public/{{note_id}}"),
        ("GET", f"{_V1}/notes/{{note_id}}/comments"),
        ("GET", f"{_V1}/date-invites/guest/view"),
        ("POST", f"{_V1}/date-invites/guest/response"),
        ("POST", f"{_V1}/date-invites/guest/rsvp"),
        ("GET", f"{_V1}/files/public/{{filename}}"),
        ("GET", f"{_V1}/shop/categories/"),
        ("GET", f"{_V1}/shop/shipping-methods/"),
        ("POST", f"{_V1}/shop/store-map/callback"),
        ("POST", f"{_V1}/shop/payments/notify"),
        ("POST", f"{_V1}/shop/payments/result"),
        ("GET", f"{_V1}/shop/products/"),
        ("GET", f"{_V1}/shop/products/variants"),
        ("GET", f"{_V1}/shop/products/{{product_id}}"),
    }
)
# 以 refresh_token Cookie 驗證，缺 Cookie 時由 endpoint 自行處理，不走 access_token 依賴
_REFRESH_COOKIE_ROUTES = frozenset({("POST", f"{_V1}/auth/refresh"), ("POST", f"{_V1}/auth/logout")})


async def _operations(async_client: AsyncClient) -> list[tuple[str, str, dict[str, object]]]:
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    paths: dict[str, dict[str, dict[str, object]]] = response.json()["paths"]
    return [
        (method.upper(), path, operation)
        for path, operations in paths.items()
        for method, operation in operations.items()
        if method in _HTTP_METHODS
    ]


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def _scheme_names(operation: dict[str, object]) -> set[str]:
    security = operation.get("security") or []
    assert isinstance(security, list)
    return {name for requirement in security for name in requirement}


async def test_routes_given_openapi_will_declare_cookie_security_except_explicit_public_whitelist(
    async_client: AsyncClient,
) -> None:
    operations = await _operations(async_client)

    unsecured = {(method, path) for method, path, operation in operations if not _scheme_names(operation)}

    assert unsecured == _PUBLIC_ROUTES
    assert all(
        _scheme_names(operation) <= {"AccessTokenCookie", "RefreshTokenCookie"} for _, _, operation in operations
    )


async def test_routes_given_anonymous_request_will_return_401_for_every_non_public_route(
    async_client: AsyncClient,
) -> None:
    operations = await _operations(async_client)
    exempt = _PUBLIC_ROUTES | _REFRESH_COOKIE_ROUTES

    failures: list[str] = []
    for method, path, _ in operations:
        if (method, path) in exempt:
            continue
        response = await async_client.request(method, _concrete(path), json={} if method != "GET" else None)
        if response.status_code != 401:
            failures.append(f"{method} {path} -> {response.status_code}")

    assert failures == []


async def test_admin_routes_given_normal_user_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    admin_operations = [(m, p) for m, p, _ in await _operations(async_client) if p.startswith(f"{_V1}/admin/")]
    assert admin_operations

    failures: list[str] = []
    for method, path in admin_operations:
        response = await async_client.request(
            method, _concrete(path), headers=headers, json={} if method != "GET" else None
        )
        if response.status_code != 403:
            failures.append(f"{method} {path} -> {response.status_code}")

    assert failures == []
