"""BodyMetric API 的授權隔離、公式黃金值、tombstone 重送與寫入原子性。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.features.health.repositories import BodyMetricLogRepository
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/body-metrics"
_MODULES = frozenset({ModuleCode.BODY_METRIC})

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_body_metric_routes_given_user_without_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """BODY_METRIC router guard 套用到 latest／sync／POST／PATCH／DELETE。"""
    headers = await _headers(async_client, api_user_factory, frozenset())

    responses = [
        await async_client.get(_BASE + "/latest", headers=headers),
        await async_client.get(_BASE + "/sync", headers=headers),
        await async_client.post(_BASE + "/", headers=headers, json={"record_date": "2026-06-01", "weight": 70}),
        await async_client.patch(f"{_BASE}/1", headers=headers, json={"weight": 71}),
        await async_client.delete(f"{_BASE}/1", headers=headers),
    ]

    assert [response.status_code for response in responses] == [403] * 5


async def test_body_metric_given_other_user_and_admin_will_isolate_rows_and_reject_foreign_writes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """他人看不到 active／tombstone；他人與 Admin 都不能代改、代刪，資料不變。"""
    owner = await _headers(async_client, api_user_factory, _MODULES)
    viewer = await _headers(async_client, api_user_factory, _MODULES)
    kept = await _create(async_client, owner, "2026-06-01", 70)
    tombstone = await _create(async_client, owner, "2026-06-02", 69)
    assert (await async_client.delete(f"{_BASE}/{tombstone['id']}", headers=owner)).status_code == 200
    admin = await _admin_headers(async_client)

    listed = _data(await async_client.get(_BASE + "/", headers=viewer))["items"]
    synced = _data(await async_client.get(_BASE + "/sync", headers=viewer))["items"]
    latest = await async_client.get(_BASE + "/latest", headers=viewer)
    writes = [
        await async_client.patch(f"{_BASE}/{kept['id']}", headers=viewer, json={"weight": 99}),
        await async_client.delete(f"{_BASE}/{kept['id']}", headers=viewer),
        await async_client.patch(f"{_BASE}/{kept['id']}", headers=admin, json={"weight": 98}),
    ]

    assert listed == [] and synced == []
    assert latest.status_code == 404
    # 他人的紀錄與不存在同回 404（不洩漏 id 存在性，L-005）
    assert [response.status_code for response in writes] == [404, 404, 404]
    [persisted] = _data(await async_client.get(_BASE + "/", headers=owner))["items"]
    assert (persisted["id"], persisted["weight"]) == (kept["id"], 70.0)


async def test_body_metric_given_fixed_profile_and_metrics_will_return_golden_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Mifflin-St Jeor 男性 36 歲、70 kg、175 cm、moderate 的精確 BMR／TDEE／目標熱量。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    profile = await async_client.patch("/v1/users/me", headers=headers, json={"gender": "M", "birthday": "1990-01-01"})
    assert profile.status_code == 200

    created = await _create(async_client, headers, "2026-06-01", 70, height=175, activity_level="moderate")
    [persisted] = _data(await async_client.get(_BASE + "/", headers=headers))["items"]

    # BMR = 10×70 + 6.25×175 − 5×36 + 5 = 1618.75；TDEE = 1618.75 × 1.55 = 2509.06；維持體重 offset 0
    for snapshot in (created, persisted):
        assert (snapshot["bmr"], snapshot["tdee"], snapshot["target_calories"]) == (1618.75, 2509.06, 2509)


async def test_body_metric_given_same_client_uuid_after_delete_will_return_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """刪除後以相同 client_uuid 重送回傳原 ID、不復活，sync 仍為 tombstone。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    payload = {"record_date": "2026-06-03", "weight": 72, "client_uuid": str(UUID(int=7071))}
    created = _data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    assert (await async_client.delete(f"{_BASE}/{created['id']}", headers=headers)).status_code == 200

    replay = _data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    synced = {item["id"]: item for item in _data(await async_client.get(_BASE + "/sync", headers=headers))["items"]}

    assert replay["id"] == created["id"]
    assert _data(await async_client.get(_BASE + "/", headers=headers))["items"] == []
    assert synced[created["id"]]["deleted_at"] is not None


async def test_body_metric_given_same_client_uuid_and_payload_twice_will_return_existing_row(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """未刪除的紀錄以相同 client_uuid 與 payload 重送：回既有資源、同一 id，DB 只有一筆。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    payload = {"record_date": "2026-06-05", "weight": 68, "client_uuid": str(UUID(int=7072))}

    first = _data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    replay = _data(await async_client.post(_BASE + "/", headers=headers, json=payload))
    listed = _data(await async_client.get(_BASE + "/", headers=headers))["items"]
    synced = _data(await async_client.get(_BASE + "/sync", headers=headers))["items"]

    assert replay["id"] == first["id"]
    assert [item["id"] for item in listed] == [first["id"]]
    assert [item["id"] for item in synced] == [first["id"]]


async def test_body_metric_given_client_uuid_owned_by_other_user_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """client_uuid 全表唯一；撞到他人紀錄時回 typed 409，不外洩也不新增資料。"""
    owner = await _headers(async_client, api_user_factory, _MODULES)
    other = await _headers(async_client, api_user_factory, _MODULES)
    payload = {"record_date": "2026-06-04", "weight": 65, "client_uuid": str(UUID(int=7034))}
    _data(await async_client.post(_BASE + "/", headers=owner, json=payload))

    collided = await async_client.post(_BASE + "/", headers=other, json=payload)

    assert collided.status_code == 409
    assert collided.json()["message"] == "用戶端識別碼衝突，請重新產生後再試一次。"
    assert _data(await async_client.get(_BASE + "/sync", headers=other))["items"] == []


async def test_body_metric_writes_given_failure_after_flush_will_keep_previous_state(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """建立 INSERT 後、修改 UPDATE 後、刪除軟刪後注入失敗，資料都維持寫入前的狀態。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    existing = await _create(async_client, headers, "2026-06-05", 80)
    for name in ("create", "update", "soft_delete"):
        _fail_after(monkeypatch, BodyMetricLogRepository, name)

    created = await async_client.post(_BASE + "/", headers=headers, json={"record_date": "2026-06-06", "weight": 81})
    patched = await async_client.patch(f"{_BASE}/{existing['id']}", headers=headers, json={"weight": 82})
    deleted = await async_client.delete(f"{_BASE}/{existing['id']}", headers=headers)

    assert (created.status_code, patched.status_code, deleted.status_code) == (500, 500, 500)
    [persisted] = _data(await async_client.get(_BASE + "/", headers=headers))["items"]
    assert (persisted["id"], persisted["weight"]) == (existing["id"], 80.0)


def _fail_after(monkeypatch: pytest.MonkeyPatch, owner: type, name: str) -> None:
    """先執行原方法（寫入已 flush），再拋出與 flush 失敗相同型別的 DatabaseError。"""
    original: Callable[..., Awaitable[Any]] = getattr(owner, name)

    async def failing(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise DatabaseError(message="injected")

    monkeypatch.setattr(owner, name, failing)


async def _create(
    client: AsyncClient, headers: dict[str, str], record_date: str, weight: float, **extra: object
) -> dict[str, Any]:
    payload = {"record_date": record_date, "weight": weight, **extra}
    return _data(await client.post(_BASE + "/", headers=headers, json=payload))


async def _headers(client: AsyncClient, factory: ApiUserFactory, modules: frozenset[ModuleCode]) -> dict[str, str]:
    return auth_headers(await async_login(client, await factory.create(module_codes=modules)))


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return auth_headers(token)


def _data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert isinstance(data, dict)
    return data
