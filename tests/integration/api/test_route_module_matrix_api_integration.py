"""路由層級的模組矩陣：新增端點漏掛 `require_module` 時必須讓測試失敗。

以 OpenAPI 列舉所有需登入、非 admin 的 HTTP 路由，用「不持有任何模組」的一般 User 發請求：
- 不在免模組白名單的路由必須回 403（模組守衛先於 body／path 驗證與資源查詢）。
- 免模組白名單是顯式清單並逐項說明理由；新增免模組路由必須同時修改本檔。
WebSocket 不在 OpenAPI 內，由各自的握手測試涵蓋。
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

# 綠界以公開跨站表單送入，無 Cookie 及 Module 需求；不得放進需登入的白名單。
_PUBLIC_PAYMENT_ROUTES = frozenset({("POST", f"{_V1}/shop/payments/notify"), ("POST", f"{_V1}/shop/payments/result")})

# 刻意只需登入、不需任何模組的路由；每組都對應 CONTEXT.md／ADR 的明文規則
_MODULE_EXEMPT_ROUTES = frozenset(
    {
        # 帳號本身：個人資料、查看可用模組、申請模組（尚未持有模組才需要申請）
        ("GET", f"{_V1}/users/me"),
        ("PATCH", f"{_V1}/users/me"),
        ("GET", f"{_V1}/users/modules"),
        ("POST", f"{_V1}/users/modules/{{module_code}}/apply"),
        # 登出屬於 Session 本身（撤銷目前 token），與模組無關；且會使後續請求全部 401，必須排除
        ("POST", f"{_V1}/auth/logout"),
        # Shop 不掛 Module，Shipping Address 與門市選擇只需登入（ADR-0015）。
        ("GET", f"{_V1}/shop/shipping-addresses/"),
        ("POST", f"{_V1}/shop/shipping-addresses/"),
        ("PATCH", f"{_V1}/shop/shipping-addresses/{{address_id}}"),
        ("DELETE", f"{_V1}/shop/shipping-addresses/{{address_id}}"),
        ("POST", f"{_V1}/shop/store-map/sessions"),
        ("GET", f"{_V1}/shop/store-map/sessions/{{token}}"),
        ("POST", f"{_V1}/shop/checkout/preview"),
        ("POST", f"{_V1}/shop/orders/"),
        ("GET", f"{_V1}/shop/orders/"),
        ("GET", f"{_V1}/shop/orders/{{order_number}}"),
        ("POST", f"{_V1}/shop/orders/{{order_number}}/cancel"),
        ("POST", f"{_V1}/shop/orders/{{order_number}}/payments"),
        # 前端啟動時依登入狀態讀取的共用資料與同步狀態，本身不屬於任何模組
        ("GET", f"{_V1}/options/"),
        ("GET", f"{_V1}/options/finance"),
        ("GET", f"{_V1}/sync/status"),
        # 推播訂閱屬於裝置／帳號設定
        ("POST", f"{_V1}/notifications/subscriptions"),
        ("DELETE", f"{_V1}/notifications/subscriptions"),
        # Life Calculator 沒有對應的 ModuleCode（MODULE_CATALOG 無此項目），登入即可使用
        ("GET", f"{_V1}/life-calculator/people/"),
        ("POST", f"{_V1}/life-calculator/people/"),
        ("GET", f"{_V1}/life-calculator/people/sync"),
        ("PATCH", f"{_V1}/life-calculator/people/{{person_id}}"),
        ("DELETE", f"{_V1}/life-calculator/people/{{person_id}}"),
        ("GET", f"{_V1}/life-calculator/goals/"),
        ("POST", f"{_V1}/life-calculator/goals/"),
        ("GET", f"{_V1}/life-calculator/goals/sync"),
        ("PATCH", f"{_V1}/life-calculator/goals/{{goal_id}}"),
        ("DELETE", f"{_V1}/life-calculator/goals/{{goal_id}}"),
        # 記帳系統預設分類：Local-Only 模式（無 FINANCE 權限）的裝置也要能讀（見 finance/__init__.py）
        ("GET", f"{_V1}/finance/category-defaults/"),
        # 筆記留言：留言對象是 public Note，與 NOTE 模組（管理自己的筆記）無關，只需登入
        ("GET", f"{_V1}/notes/{{note_id}}/comments/mine"),
        ("POST", f"{_V1}/notes/{{note_id}}/comments"),
        ("PATCH", f"{_V1}/notes/{{note_id}}/comments/{{comment_id}}"),
        ("DELETE", f"{_V1}/notes/{{note_id}}/comments/{{comment_id}}"),
        # Chat：僅「建立房間」需要 CHAT 模組，瀏覽與加入既有房間不需要（CONTEXT.md ChatRoom）
        ("GET", f"{_V1}/chat/rooms"),
        ("GET", f"{_V1}/chat/rooms/{{room_id}}"),
        ("PATCH", f"{_V1}/chat/rooms/{{room_id}}"),
        ("DELETE", f"{_V1}/chat/rooms/{{room_id}}"),
        ("PATCH", f"{_V1}/chat/rooms/{{room_id}}/me"),
        ("DELETE", f"{_V1}/chat/rooms/{{room_id}}/members/{{user_id}}"),
        ("GET", f"{_V1}/chat/rooms/{{room_id}}/members"),
        ("POST", f"{_V1}/chat/rooms/{{room_id}}/members/{{user_id}}/unban"),
        ("GET", f"{_V1}/chat/rooms/{{room_id}}/messages"),
        ("PATCH", f"{_V1}/chat/rooms/{{room_id}}/messages/{{message_id}}"),
        ("DELETE", f"{_V1}/chat/rooms/{{room_id}}/messages/{{message_id}}"),
        # Coaching：學員端與關係管理只需登入；教練端寫入／發邀請另掛 FITNESS_COACHING（ADR-0011）
        ("GET", f"{_V1}/coaching/invitations"),
        ("POST", f"{_V1}/coaching/invitations/{{invitation_id}}/revoke"),
        ("POST", f"{_V1}/coaching/invitations/preview"),
        ("POST", f"{_V1}/coaching/invitations/accept"),
        ("GET", f"{_V1}/coaching/relationships"),
        ("GET", f"{_V1}/coaching/relationships/{{relationship_id}}"),
        ("POST", f"{_V1}/coaching/relationships/{{relationship_id}}/end"),
    }
)


async def _authenticated_operations(async_client: AsyncClient) -> set[tuple[str, str]]:
    """OpenAPI 中以 AccessTokenCookie 保護、且非 `/admin/` 的 (method, path)。"""
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    paths: dict[str, dict[str, dict[str, object]]] = response.json()["paths"]
    operations: set[tuple[str, str]] = set()
    for path, path_item in paths.items():
        if path.startswith(f"{_V1}/admin/"):
            continue
        for method, operation in path_item.items():
            security = operation.get("security") or []
            assert isinstance(security, list)
            if method in _HTTP_METHODS and any("AccessTokenCookie" in requirement for requirement in security):
                operations.add((method.upper(), path))
    return operations


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


async def test_module_exempt_whitelist_given_openapi_will_only_list_existing_authenticated_routes(
    async_client: AsyncClient,
) -> None:
    """白名單不得殘留已移除或改名的路由，避免它悄悄放行同名的新路由。"""
    operations = await _authenticated_operations(async_client)

    assert sorted(_MODULE_EXEMPT_ROUTES - operations) == []


async def test_payment_routes_given_openapi_will_require_neither_login_nor_module(async_client: AsyncClient) -> None:
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for method, path in _PUBLIC_PAYMENT_ROUTES:
        assert not paths[path][method.lower()].get("security")
    assert not _PUBLIC_PAYMENT_ROUTES & await _authenticated_operations(async_client)


async def test_routes_given_user_without_modules_will_return_403_except_explicit_exempt_whitelist(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """未掛模組守衛的新路由會在此以「METHOD path -> status」列出。"""
    credentials = await api_user_factory.create(module_codes=frozenset())
    headers = auth_headers(await async_login(async_client, credentials))
    operations = await _authenticated_operations(async_client)
    assert operations - _MODULE_EXEMPT_ROUTES

    failures: list[str] = []
    for method, path in sorted(operations - _MODULE_EXEMPT_ROUTES):
        response = await async_client.request(
            method, _concrete(path), headers=headers, json={} if method != "GET" else None
        )
        if response.status_code != 403:
            failures.append(f"{method} {path} -> {response.status_code}（缺 require_module？）")

    assert failures == [], "\n".join(failures)
