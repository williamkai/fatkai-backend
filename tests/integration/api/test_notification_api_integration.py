# tests/integration/api/test_notification_api_integration.py
"""Notification 推播訂閱 REST 端點整合測試（真實 DB，經 HTTP）。

聚焦 M-01 迴歸：`subscribe`/`unsubscribe` 先前完全沒有測試覆蓋。核對 subscribe 的
endpoint 全站唯一覆寫語意、unsubscribe 的 owner-scoped 刪除語意都真的落地於 DB。
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.features.notification.constants import PUSH_SUBSCRIPTIONS_MAX_PER_USER
from app.features.notification.models import PushSubscription
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/notifications/subscriptions"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _subscribe_payload(endpoint: str) -> dict[str, str]:
    return {"endpoint": endpoint, "p256dh": "p256dh-key", "auth": "auth-key", "user_agent": "pytest-agent"}


async def _login_headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    credentials = await api_user_factory.create()
    return auth_headers(await async_login(async_client, credentials))


async def test_subscribe_given_new_endpoint_will_persist_and_return_it(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"

    response = await async_client.post(_BASE, headers=headers, json=_subscribe_payload(endpoint))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["endpoint"] == endpoint
    assert data["user_agent"] == "pytest-agent"

    async with transactional_session_factory() as session:
        row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        assert row is not None


async def test_subscribe_given_endpoint_already_owned_by_another_user_will_overwrite_ownership(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """同一裝置換帳號登入時直接覆寫既有 row 的歸屬，而不是回錯誤或建立第二筆。"""
    first_credentials = await api_user_factory.create()
    first_headers = auth_headers(await async_login(async_client, first_credentials))
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
    await async_client.post(_BASE, headers=first_headers, json=_subscribe_payload(endpoint))

    second_headers = await _login_headers(async_client, api_user_factory)
    response = await async_client.post(_BASE, headers=second_headers, json=_subscribe_payload(endpoint))
    assert response.status_code == 200

    async with transactional_session_factory() as session:
        stmt = select(PushSubscription).where(PushSubscription.endpoint == endpoint)
        rows = list((await session.scalars(stmt)).all())
        assert len(rows) == 1
        assert rows[0].user_id != first_credentials.user_id


async def test_unsubscribe_given_owner_will_delete_and_return_true(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
    await async_client.post(_BASE, headers=headers, json=_subscribe_payload(endpoint))

    response = await async_client.request("DELETE", _BASE, headers=headers, json={"endpoint": endpoint})

    assert response.status_code == 200
    assert response.json()["data"] is True
    async with transactional_session_factory() as session:
        row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        assert row is None


async def test_unsubscribe_given_endpoint_owned_by_another_user_will_return_false_and_not_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """owner-scoped：別人的 endpoint 視同不存在，回傳 false 而非洩漏或誤刪。"""
    owner_credentials = await api_user_factory.create()
    owner_headers = auth_headers(await async_login(async_client, owner_credentials))
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
    await async_client.post(_BASE, headers=owner_headers, json=_subscribe_payload(endpoint))

    attacker_headers = await _login_headers(async_client, api_user_factory)
    response = await async_client.request("DELETE", _BASE, headers=attacker_headers, json={"endpoint": endpoint})

    assert response.status_code == 200
    assert response.json()["data"] is False
    async with transactional_session_factory() as session:
        row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        assert row is not None


async def test_subscribe_given_unauthenticated_will_return_401(async_client: AsyncClient) -> None:
    response = await async_client.post(_BASE, json=_subscribe_payload("https://fcm.googleapis.com/fcm/send/anon"))
    assert response.status_code == 401


async def test_subscribe_given_internal_endpoint_will_return_422_and_not_persist(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    endpoint = "http://127.0.0.1:8000/internal"

    response = await async_client.post(_BASE, headers=headers, json=_subscribe_payload(endpoint))

    assert response.status_code == 422
    async with transactional_session_factory() as session:
        row = await session.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        assert row is None


async def test_unsubscribe_given_endpoint_in_query_will_reject_to_keep_it_out_of_access_logs(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-065：endpoint 是推播 capability，不可放在 URL query（會寫入 access log）；只接受 JSON body。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))

    response = await async_client.delete(_BASE, headers=headers, params={"endpoint": "https://fcm.googleapis.com/x"})

    assert response.status_code == 422


async def test_subscription_endpoints_given_success_will_return_full_response_envelope_and_read_shape(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-093：subscribe／unsubscribe 的成功回應完整 envelope 與 Read 欄位固定，不回傳金鑰。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"

    created = await async_client.post(_BASE, headers=headers, json=_subscribe_payload(endpoint))
    removed = await async_client.request("DELETE", _BASE, headers=headers, json={"endpoint": endpoint})

    assert set(created.json()) == {"result", "code", "message", "data"}
    assert created.json()["result"] is True
    assert set(created.json()["data"]) == {"id", "endpoint", "user_agent", "created_at"}
    assert created.json()["data"]["endpoint"] == endpoint
    assert removed.json()["data"] is True
    assert set(removed.json()) == {"result", "code", "message", "data"}


async def test_subscribe_given_invalid_body_will_return_422_with_error_list_data(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-093：body 驗證失敗回 422，data 為錯誤清單；不合法的 endpoint 網域也被拒絕。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))

    missing = await async_client.post(_BASE, headers=headers, json={"endpoint": "https://fcm.googleapis.com/x"})
    bad_domain = await async_client.post(_BASE, headers=headers, json=_subscribe_payload("https://evil.example.com/x"))

    assert missing.status_code == bad_domain.status_code == 422
    assert isinstance(missing.json()["data"], list)
    assert isinstance(bad_domain.json()["data"], list)


@pytest.mark.parametrize(
    ("field", "too_long"),
    [("p256dh", "k" * 256), ("auth", "k" * 256), ("user_agent", "u" * 256)],
    ids=["p256dh", "auth", "user_agent"],
)
async def test_subscribe_given_field_over_length_limit_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    field: str,
    too_long: str,
) -> None:
    """R-093：各欄位長度上限固定（key 255、User-Agent 255、endpoint 500），超過回 422；user_agent 可省略。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"

    response = await async_client.post(_BASE, headers=headers, json={**_subscribe_payload(endpoint), field: too_long})

    assert response.status_code == 422
    assert isinstance(response.json()["data"], list)


async def test_subscribe_given_endpoint_over_length_limit_or_missing_user_agent_will_follow_contract(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-093：endpoint 超過 500 字元回 422；沒帶 user_agent（nullable）仍可訂閱並回 null。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    long_endpoint = "https://fcm.googleapis.com/fcm/send/" + "a" * 500
    payload = _subscribe_payload(f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}")
    payload.pop("user_agent")

    too_long = await async_client.post(_BASE, headers=headers, json=_subscribe_payload(long_endpoint))
    without_agent = await async_client.post(_BASE, headers=headers, json=payload)

    assert too_long.status_code == 422
    assert without_agent.status_code == 200
    assert without_agent.json()["data"]["user_agent"] is None


async def test_subscribe_given_over_per_user_limit_will_keep_only_newest_subscriptions(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """S16：單一使用者超過訂閱上限時淘汰最舊的，數量維持上限。"""
    headers = await _login_headers(async_client, api_user_factory)
    endpoints = [
        f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}" for _ in range(PUSH_SUBSCRIPTIONS_MAX_PER_USER + 2)
    ]

    for endpoint in endpoints:
        response = await async_client.post(_BASE, headers=headers, json=_subscribe_payload(endpoint))
        assert response.status_code == 200, response.text

    async with transactional_session_factory() as session:
        stored = set(
            (
                await session.scalars(select(PushSubscription.endpoint).where(PushSubscription.endpoint.in_(endpoints)))
            ).all()
        )
    assert stored == set(endpoints[-PUSH_SUBSCRIPTIONS_MAX_PER_USER:])
