# tests/integration/api/test_life_calculator_api_integration.py
"""life_calculator（追蹤對象／人生目標）REST 端點整合測試（真實 DB，經 HTTP）。

補上 deep-code-review `L-14`：此 feature 先前只有單元 mock 測試。這裡驗證 owner-scope、
`client_uuid` 冪等、刪除追蹤對象後目標解綁、`/sync` tombstone、生日與人數上限等契約真的落地。
"""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.exceptions import DatabaseError
from app.features.life_calculator.constants import LIFE_CALCULATOR_PEOPLE_MAX_PER_USER
from app.features.life_calculator.repositories import LifeGoalRepository
from app.utils.date_utils import today_tpe
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_PEOPLE = "/v1/life-calculator/people/"
_GOALS = "/v1/life-calculator/goals/"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize("endpoint", (_PEOPLE, _GOALS))
async def test_create_given_other_user_client_uuid_will_return_conflict_without_new_row(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, endpoint: str
) -> None:
    payload: dict[str, object] = {"title": "目標"} if endpoint == _GOALS else _person_payload()
    payload["client_uuid"] = str(uuid4())
    owner = await _login_headers(async_client, api_user_factory)
    first = await async_client.post(endpoint, headers=owner, json=payload)
    assert first.status_code == 200, first.text
    other = await _login_headers(async_client, api_user_factory)

    collision = await async_client.post(endpoint, headers=other, json=payload)
    assert collision.status_code == 409, collision.text
    assert collision.json()["code"] == "RES_CONFLICT"
    listed = await async_client.get(endpoint, headers=other)
    rows = listed.json()["data"] if endpoint == _PEOPLE else listed.json()["data"]["items"]
    assert rows == []


@pytest.mark.parametrize("endpoint", (_PEOPLE, _GOALS))
@pytest.mark.parametrize("record_id", (0, 2_147_483_648))
async def test_life_calculator_path_given_invalid_id_will_return_422(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, endpoint: str, record_id: int
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    response = await async_client.delete(f"{endpoint}{record_id}", headers=headers)
    assert response.status_code == 422


def _person_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {"relation_label": "媽媽", "birthday": "1970-01-01", "gender": "F"}
    payload.update(overrides)
    return payload


async def _login_headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    credentials = await api_user_factory.create()
    return auth_headers(await async_login(async_client, credentials))


async def _create_person(async_client: AsyncClient, headers: dict[str, str], **overrides: object) -> dict:
    response = await async_client.post(_PEOPLE, headers=headers, json=_person_payload(**overrides))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_person_crud_given_other_user_will_reject_update_and_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner_headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, owner_headers)
    other_headers = await _login_headers(async_client, api_user_factory)

    patched = await async_client.patch(
        f"{_PEOPLE}{person['id']}", headers=other_headers, json={"relation_label": "別人的媽媽"}
    )
    deleted = await async_client.delete(f"{_PEOPLE}{person['id']}", headers=other_headers)
    listed = await async_client.get(_PEOPLE, headers=other_headers)

    missing = await async_client.patch(f"{_PEOPLE}999999999", headers=other_headers, json={"relation_label": "不存在"})

    # L-058：外人 ID 與不存在 ID 回應一致（404），不讓呼叫者以 ID 探測他人資源
    assert patched.status_code == 404
    assert patched.json()["code"] == "RES_NOT_FOUND"
    assert patched.json() == missing.json()
    assert deleted.status_code == 404
    assert listed.json()["data"] == []


async def test_person_create_given_same_client_uuid_will_return_existing_row(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    client_uuid = str(uuid4())

    first = await _create_person(async_client, headers, client_uuid=client_uuid)
    second = await _create_person(async_client, headers, client_uuid=client_uuid, relation_label="重送")
    listed = await async_client.get(_PEOPLE, headers=headers)

    assert second["id"] == first["id"]
    assert second["relation_label"] == "媽媽"
    assert len(listed.json()["data"]) == 1


async def test_person_create_given_future_birthday_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    tomorrow = (today_tpe() + timedelta(days=1)).isoformat()

    created = await async_client.post(_PEOPLE, headers=headers, json=_person_payload(birthday=tomorrow))
    person = await _create_person(async_client, headers)
    patched = await async_client.patch(f"{_PEOPLE}{person['id']}", headers=headers, json={"birthday": tomorrow})

    assert created.status_code == 422
    assert patched.status_code == 422


async def test_person_create_given_limit_reached_will_return_400(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    for index in range(LIFE_CALCULATOR_PEOPLE_MAX_PER_USER):
        await _create_person(async_client, headers, relation_label=f"家人 {index}")

    over_limit = await async_client.post(_PEOPLE, headers=headers, json=_person_payload(relation_label="多一位"))

    assert over_limit.status_code == 400
    assert over_limit.json()["code"] == "BIZ_RULE_VIOLATION"


async def test_delete_person_given_bound_goals_will_unbind_goals_and_emit_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, headers)
    goal_response = await async_client.post(
        _GOALS, headers=headers, json={"title": "陪媽媽環島", "person_id": person["id"]}
    )
    assert goal_response.status_code == 200
    goal_id = goal_response.json()["data"]["id"]

    deleted = await async_client.delete(f"{_PEOPLE}{person['id']}", headers=headers)
    goals = await async_client.get(_GOALS, headers=headers)
    sync = await async_client.get(f"{_PEOPLE}sync", headers=headers)

    assert deleted.status_code == 200
    goal_rows = {row["id"]: row for row in goals.json()["data"]["items"]}
    assert goal_rows[goal_id]["person_id"] is None
    sync_rows = {row["id"]: row for row in sync.json()["data"]["items"]}
    assert sync_rows[person["id"]]["deleted_at"] is not None


async def test_goal_given_other_users_person_or_goal_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner_headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, owner_headers)
    goal = (await async_client.post(_GOALS, headers=owner_headers, json={"title": "學會彈鋼琴"})).json()["data"]
    other_headers = await _login_headers(async_client, api_user_factory)

    bind_foreign_person = await async_client.post(
        _GOALS, headers=other_headers, json={"title": "偷綁別人的對象", "person_id": person["id"]}
    )
    patch_foreign_goal = await async_client.patch(
        f"{_GOALS}{goal['id']}", headers=other_headers, json={"title": "改別人的目標"}
    )
    delete_foreign_goal = await async_client.delete(f"{_GOALS}{goal['id']}", headers=other_headers)

    assert bind_foreign_person.status_code == 400
    assert bind_foreign_person.json()["code"] == "BIZ_RULE_VIOLATION"
    missing_goal = await async_client.patch(f"{_GOALS}999999999", headers=other_headers, json={"title": "不存在"})
    assert patch_foreign_goal.status_code == 404
    assert patch_foreign_goal.json() == missing_goal.json()
    assert delete_foreign_goal.status_code == 404


async def test_goal_update_given_first_quantify_will_fill_default_current_and_step(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _login_headers(async_client, api_user_factory)
    goal = (await async_client.post(_GOALS, headers=headers, json={"title": "背單字"})).json()["data"]
    assert goal["target_quantity"] is None

    quantified = await async_client.patch(f"{_GOALS}{goal['id']}", headers=headers, json={"target_quantity": 100})
    progressed = await async_client.patch(
        f"{_GOALS}{goal['id']}", headers=headers, json={"current_quantity": 30, "target_quantity": 200}
    )
    cleared = await async_client.patch(f"{_GOALS}{goal['id']}", headers=headers, json={"target_quantity": None})

    assert quantified.json()["data"]["current_quantity"] == 0
    assert quantified.json()["data"]["quantity_step"] == 1
    assert progressed.json()["data"]["current_quantity"] == 30
    assert progressed.json()["data"]["quantity_step"] == 1
    assert cleared.json()["data"]["current_quantity"] is None
    assert cleared.json()["data"]["quantity_step"] is None


async def test_goal_update_given_quantity_fields_breaking_invariant_will_reject_with_400(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """M-011：已量化目標不可清空 current；未量化目標不可單獨設定 current，且被拒絕時資料不變。"""
    headers = await _login_headers(async_client, api_user_factory)
    quantified = (
        await async_client.post(
            _GOALS, headers=headers, json={"title": "背單字", "target_quantity": 100, "quantity_unit": "個"}
        )
    ).json()["data"]
    plain = (await async_client.post(_GOALS, headers=headers, json={"title": "學鋼琴"})).json()["data"]

    clear_current = await async_client.patch(
        f"{_GOALS}{quantified['id']}", headers=headers, json={"current_quantity": None}
    )
    set_current_only = await async_client.patch(f"{_GOALS}{plain['id']}", headers=headers, json={"current_quantity": 5})
    listed = await async_client.get(_GOALS, headers=headers)

    assert clear_current.status_code == 400
    assert set_current_only.status_code == 400
    rows = {row["id"]: row for row in listed.json()["data"]["items"]}
    assert rows[quantified["id"]]["current_quantity"] == 0
    assert rows[plain["id"]]["current_quantity"] is None


async def test_goal_search_and_sync_given_two_users_will_never_leak_other_users_rows(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-081：Goal search 與 Person／Goal sync 只回自己的資料，另一位使用者看到的是空清單。"""
    owner_headers = await _login_headers(async_client, api_user_factory)
    other_headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, owner_headers)
    goal = (
        await async_client.post(_GOALS, headers=owner_headers, json={"title": "私人目標", "person_id": person["id"]})
    ).json()["data"]

    other_search = await async_client.get(_GOALS, headers=other_headers)
    other_goal_sync = await async_client.get(f"{_GOALS}sync", headers=other_headers)
    other_person_sync = await async_client.get(f"{_PEOPLE}sync", headers=other_headers)
    filter_by_foreign_person = await async_client.get(f"{_GOALS}?person_id={person['id']}", headers=other_headers)
    owner_search = await async_client.get(_GOALS, headers=owner_headers)

    assert other_search.json()["data"]["items"] == []
    assert other_goal_sync.json()["data"]["items"] == []
    assert other_person_sync.json()["data"]["items"] == []
    assert filter_by_foreign_person.json()["data"]["items"] == []
    assert [row["id"] for row in owner_search.json()["data"]["items"]] == [goal["id"]]


async def test_goal_sync_given_deleted_goal_and_unbound_person_will_emit_tombstone_and_unbind_payload(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-081：Goal sync——刪除的目標以 deleted_at tombstone 出現；刪除 Person 後綁定的目標以 person_id=null 出現。"""
    headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, headers)
    bound = (
        await async_client.post(_GOALS, headers=headers, json={"title": "會被解綁", "person_id": person["id"]})
    ).json()["data"]
    removed = (await async_client.post(_GOALS, headers=headers, json={"title": "會被刪除"})).json()["data"]

    await async_client.delete(f"{_PEOPLE}{person['id']}", headers=headers)
    await async_client.delete(f"{_GOALS}{removed['id']}", headers=headers)
    sync = await async_client.get(f"{_GOALS}sync", headers=headers)

    rows = {row["id"]: row for row in sync.json()["data"]["items"]}
    assert rows[removed["id"]]["deleted_at"] is not None
    assert rows[bound["id"]]["person_id"] is None
    assert rows[bound["id"]]["deleted_at"] is None


async def test_sync_given_since_and_keyset_cursor_will_return_only_newer_rows_without_gaps(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-081：since 只回較新的異動；帶 after_id 時以 (updated_at, id) keyset 翻頁，逐頁合併後不重複不遺漏。"""
    headers = await _login_headers(async_client, api_user_factory)
    titles = [f"目標 {index}" for index in range(5)]
    created = [
        (await async_client.post(_GOALS, headers=headers, json={"title": title})).json()["data"] for title in titles
    ]

    first_page = (await async_client.get(f"{_GOALS}sync?per_page=2", headers=headers)).json()["data"]
    collected = [row["id"] for row in first_page["items"]]
    cursor = first_page["items"][-1]
    while len(collected) < len(created):
        page = (
            await async_client.get(
                f"{_GOALS}sync",
                headers=headers,
                params={"per_page": 2, "since": cursor["updated_at"], "after_id": cursor["id"]},
            )
        ).json()["data"]
        assert page["items"], "keyset 翻頁提早結束"
        collected.extend(row["id"] for row in page["items"])
        cursor = page["items"][-1]

    assert sorted(collected) == sorted(goal["id"] for goal in created)
    assert len(collected) == len(set(collected))
    newest = created[-1]
    later = (await async_client.get(f"{_GOALS}sync", headers=headers, params={"since": newest["updated_at"]})).json()[
        "data"
    ]
    assert [row["id"] for row in later["items"]] == []


async def test_person_sync_given_since_keyset_and_delete_will_page_without_gaps_and_emit_tombstone(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-081：Person sync 以 (updated_at, id) keyset 翻頁無遺漏，刪除以 deleted_at tombstone 出現。"""
    headers = await _login_headers(async_client, api_user_factory)
    created = [await _create_person(async_client, headers, relation_label=f"對象 {index}") for index in range(5)]

    first_page = (await async_client.get(f"{_PEOPLE}sync?per_page=2", headers=headers)).json()["data"]
    collected = [row["id"] for row in first_page["items"]]
    cursor = first_page["items"][-1]
    while len(collected) < len(created):
        page = (
            await async_client.get(
                f"{_PEOPLE}sync",
                headers=headers,
                params={"per_page": 2, "since": cursor["updated_at"], "after_id": cursor["id"]},
            )
        ).json()["data"]
        assert page["items"], "keyset 翻頁提早結束"
        collected.extend(row["id"] for row in page["items"])
        cursor = page["items"][-1]
    assert sorted(collected) == sorted(person["id"] for person in created)
    assert len(collected) == len(set(collected))

    removed = created[0]
    await async_client.delete(f"{_PEOPLE}{removed['id']}", headers=headers)
    after = (await async_client.get(f"{_PEOPLE}sync", headers=headers)).json()["data"]
    tombstone = next(row for row in after["items"] if row["id"] == removed["id"])
    assert tombstone["deleted_at"] is not None


async def test_delete_person_given_unbind_fails_after_soft_delete_will_roll_back_person_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-082：soft-delete Person 成功、解除 Goal 綁定失敗時，前一步一併回滾，Person 與綁定都維持原狀。"""
    headers = await _login_headers(async_client, api_user_factory)
    person = await _create_person(async_client, headers)
    goal = (
        await async_client.post(_GOALS, headers=headers, json={"title": "陪媽媽環島", "person_id": person["id"]})
    ).json()["data"]

    async def failing_unbind(*_args: object, **_kwargs: object) -> None:
        raise DatabaseError()

    monkeypatch.setattr(LifeGoalRepository, "unbind_person", failing_unbind)
    failed = await async_client.delete(f"{_PEOPLE}{person['id']}", headers=headers)
    monkeypatch.undo()

    people = await async_client.get(_PEOPLE, headers=headers)
    goals = await async_client.get(_GOALS, headers=headers)
    assert failed.status_code == 500
    assert [row["id"] for row in people.json()["data"]] == [person["id"]]
    assert {row["id"]: row["person_id"] for row in goals.json()["data"]["items"]}[goal["id"]] == person["id"]
