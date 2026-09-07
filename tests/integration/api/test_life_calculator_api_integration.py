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

from app.features.life_calculator.constants import LIFE_CALCULATOR_PEOPLE_MAX_PER_USER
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

    assert patched.status_code == 403
    assert patched.json()["code"] == "AUTH_ACCESS_DENIED"
    assert deleted.status_code == 403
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
    assert patch_foreign_goal.status_code == 403
    assert delete_foreign_goal.status_code == 403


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
