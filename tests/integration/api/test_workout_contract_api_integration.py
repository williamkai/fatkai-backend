"""Workout API 的授權隔離、多組全量替換與寫入原子性。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response

from app.core.exceptions import DatabaseError
from app.features.fitness.repositories import WorkoutSetRepository
from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/workout-logs"
_START = "2026-06-15T01:00:00+00:00"
_MODULES = frozenset({ModuleCode.WORKOUT_LOG, ModuleCode.EXERCISE_LIB})

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_workout_routes_given_user_without_workout_log_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """WORKOUT_LOG router guard 套用到寫入、sync、dashboard 與 metadata。"""
    headers = await _headers(async_client, api_user_factory, frozenset())
    dates = {"start_date": "2026-06-01", "end_date": "2026-06-30"}

    responses = [
        await async_client.post(_BASE + "/", headers=headers, json={"title": "x", "start_time": _START, "sets": []}),
        await async_client.patch(f"{_BASE}/1", headers=headers, json={"title": "x"}),
        await async_client.delete(f"{_BASE}/1", headers=headers),
        await async_client.get(_BASE + "/sync", headers=headers),
        await async_client.post(_BASE + "/dashboard", headers=headers, json=dates),
        await async_client.get(_BASE + "/filters/metadata", headers=headers, params=dates),
    ]

    assert [response.status_code for response in responses] == [403] * 6


async def test_workout_given_second_user_will_isolate_sessions_and_private_exercise_references(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """他人 Session GET／PATCH／DELETE 回 404 且不變；list／sync 不含他人；引用他人私人動作回 404 且無副作用。"""
    owner = await _headers(async_client, api_user_factory, _MODULES)
    intruder = await _headers(async_client, api_user_factory, _MODULES)
    private_exercise = await _create_exercise(async_client, owner, "隔離私人動作")
    owned = await _create_session(async_client, owner, [_set(private_exercise, reps=5)])

    denied = [
        await async_client.get(f"{_BASE}/{owned['id']}", headers=intruder),
        await async_client.patch(f"{_BASE}/{owned['id']}", headers=intruder, json={"title": "竄改"}),
        await async_client.delete(f"{_BASE}/{owned['id']}", headers=intruder),
    ]
    listed = _data(await async_client.get(_BASE + "/", headers=intruder))["items"]
    synced = _data(await async_client.get(_BASE + "/sync", headers=intruder))["items"]
    foreign_ref = await async_client.post(
        _BASE + "/", headers=intruder, json={"title": "借用", "start_time": _START, "sets": [_set(private_exercise)]}
    )

    assert [response.status_code for response in denied] == [404, 404, 404]
    assert listed == [] and synced == []
    assert foreign_ref.status_code == 404
    assert _data(await async_client.get(_BASE + "/", headers=intruder))["items"] == []
    persisted = _data(await async_client.get(f"{_BASE}/{owned['id']}", headers=owner))
    assert persisted["title"] == owned["title"] and len(persisted["sets"]) == 1


async def test_workout_patch_given_multiple_sets_will_replace_all_with_new_order_and_values(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """多組全量 PATCH 後逐組讀回 set_order=1..N、動作與數值，舊組完整被取代。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    first = await _create_exercise(async_client, headers, "替換動作甲")
    second = await _create_exercise(async_client, headers, "替換動作乙")
    session = await _create_session(async_client, headers, [_set(first, reps=5), _set(second, reps=6), _set(first)])
    replacement = [
        _set(second, reps=12, weight="40.5", rpe="8.5"),
        _set(first, reps=3, weight="100", rpe="9"),
    ]

    await async_client.patch(f"{_BASE}/{session['id']}", headers=headers, json={"sets": replacement})
    detail = _data(await async_client.get(f"{_BASE}/{session['id']}", headers=headers))

    assert [
        (s["set_order"], s["exercise_id"], s["reps"], Decimal(str(s["weight"])), Decimal(str(s["rpe"])))
        for s in detail["sets"]
    ] == [
        (1, second, 12, Decimal("40.5"), Decimal("8.5")),
        (2, first, 3, Decimal("100"), Decimal("9")),
    ]


async def test_workout_writes_given_later_set_insert_fails_will_persist_nothing_new(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """多組 create／PATCH 在第二組寫入後失敗，create 不留下場次，PATCH 保留原本的組數。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    exercise = await _create_exercise(async_client, headers, "原子性動作")
    existing = await _create_session(async_client, headers, [_set(exercise, reps=7)])
    _fail_on_second_call(monkeypatch, WorkoutSetRepository, "create")

    created = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"title": "失敗建立", "start_time": _START, "sets": [_set(exercise), _set(exercise)]},
    )
    _fail_on_second_call(monkeypatch, WorkoutSetRepository, "create")
    patched = await async_client.patch(
        f"{_BASE}/{existing['id']}", headers=headers, json={"sets": [_set(exercise, reps=1), _set(exercise, reps=2)]}
    )

    assert (created.status_code, patched.status_code) == (500, 500)
    assert [item["id"] for item in _data(await async_client.get(_BASE + "/", headers=headers))["items"]] == [
        existing["id"]
    ]
    detail = _data(await async_client.get(f"{_BASE}/{existing['id']}", headers=headers))
    assert [(s["set_order"], s["reps"]) for s in detail["sets"]] == [(1, 7)]


async def test_workout_write_given_duplicate_set_client_uuid_in_request_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory, _MODULES)
    exercise = await _create_exercise(async_client, headers, "重複識別碼動作")
    existing = await _create_session(async_client, headers, [_set(exercise, reps=7)])
    dup = str(uuid4())
    sets = [{**_set(exercise), "client_uuid": dup}, {**_set(exercise), "client_uuid": dup}]

    created = await async_client.post(_BASE + "/", headers=headers, json={"start_time": _START, "sets": sets})
    patched = await async_client.patch(f"{_BASE}/{existing['id']}", headers=headers, json={"sets": sets})

    assert (created.status_code, patched.status_code) == (422, 422)
    detail = _data(await async_client.get(f"{_BASE}/{existing['id']}", headers=headers))
    assert [s["reps"] for s in detail["sets"]] == [7]


async def test_workout_write_given_set_client_uuid_used_by_other_session_will_return_409_and_rollback(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """跨場次撞 set client_uuid：POST 不留新場次、PATCH 保留舊組數，皆回 409。"""
    headers = await _headers(async_client, api_user_factory, _MODULES)
    exercise = await _create_exercise(async_client, headers, "撞鍵動作")
    taken = str(uuid4())
    await _create_session(async_client, headers, [{**_set(exercise), "client_uuid": taken}])
    target = await _create_session(async_client, headers, [_set(exercise, reps=7)])
    colliding = [{**_set(exercise, reps=1), "client_uuid": taken}]

    created = await async_client.post(_BASE + "/", headers=headers, json={"start_time": _START, "sets": colliding})
    patched = await async_client.patch(f"{_BASE}/{target['id']}", headers=headers, json={"sets": colliding})

    assert (created.status_code, patched.status_code) == (409, 409)
    assert len(_data(await async_client.get(_BASE + "/", headers=headers))["items"]) == 2
    detail = _data(await async_client.get(f"{_BASE}/{target['id']}", headers=headers))
    assert [s["reps"] for s in detail["sets"]] == [7]


async def test_workout_write_given_set_client_uuid_used_by_other_user_will_return_409(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await _headers(async_client, api_user_factory, _MODULES)
    other = await _headers(async_client, api_user_factory, _MODULES)
    taken = str(uuid4())
    owner_exercise = await _create_exercise(async_client, owner, "他人撞鍵動作甲")
    other_exercise = await _create_exercise(async_client, other, "他人撞鍵動作乙")
    await _create_session(async_client, owner, [{**_set(owner_exercise), "client_uuid": taken}])

    response = await async_client.post(
        _BASE + "/",
        headers=other,
        json={"start_time": _START, "sets": [{**_set(other_exercise), "client_uuid": taken}]},
    )

    assert response.status_code == 409
    assert _data(await async_client.get(_BASE + "/", headers=other))["items"] == []


async def test_workout_write_given_set_client_uuid_of_deleted_session_will_return_409(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory, _MODULES)
    exercise = await _create_exercise(async_client, headers, "墓碑撞鍵動作")
    taken = str(uuid4())
    tombstone = await _create_session(async_client, headers, [{**_set(exercise), "client_uuid": taken}])
    await async_client.delete(f"{_BASE}/{tombstone['id']}", headers=headers)

    response = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"start_time": _START, "sets": [{**_set(exercise), "client_uuid": taken}]},
    )

    assert response.status_code == 409


async def test_workout_patch_given_reusing_own_set_client_uuid_will_replace_successfully(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory, _MODULES)
    exercise = await _create_exercise(async_client, headers, "沿用識別碼動作")
    own = str(uuid4())
    session = await _create_session(async_client, headers, [{**_set(exercise, reps=5), "client_uuid": own}])

    response = await async_client.patch(
        f"{_BASE}/{session['id']}",
        headers=headers,
        json={"sets": [{**_set(exercise, reps=9), "client_uuid": own}]},
    )

    assert [s["reps"] for s in _data(response)["sets"]] == [9]


def _fail_on_second_call(monkeypatch: pytest.MonkeyPatch, owner: type, name: str) -> None:
    """第一次照常寫入，第二次在原方法 flush 後拋出與 flush 失敗相同型別的 DatabaseError。"""
    original: Callable[..., Awaitable[Any]] = getattr(owner, name)
    calls = {"count": 0}

    async def failing(*args: Any, **kwargs: Any) -> Any:
        result = await original(*args, **kwargs)
        calls["count"] += 1
        if calls["count"] == 2:
            raise DatabaseError(message="injected")
        return result

    monkeypatch.setattr(owner, name, failing)


async def _headers(client: AsyncClient, factory: ApiUserFactory, modules: frozenset[ModuleCode]) -> dict[str, str]:
    return auth_headers(await async_login(client, await factory.create(module_codes=modules)))


async def _create_exercise(client: AsyncClient, headers: dict[str, str], name: str) -> int:
    exercise_id = _data(await client.post("/v1/exercises/", headers=headers, json={"name": name, "part": "背"}))["id"]
    assert isinstance(exercise_id, int)
    return exercise_id


async def _create_session(client: AsyncClient, headers: dict[str, str], sets: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {"title": "契約訓練", "start_time": _START, "sets": sets}
    return _data(await client.post(_BASE + "/", headers=headers, json=payload))


def _set(exercise_id: int, *, reps: int = 10, weight: str = "20", rpe: str | None = None) -> dict[str, Any]:
    return {"exercise_id": exercise_id, "reps": reps, "weight": weight, "rpe": rpe}


def _data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert isinstance(data, dict)
    return data
