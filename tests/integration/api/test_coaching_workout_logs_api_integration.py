from __future__ import annotations

from typing import Any, cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from app.features.user.models import SystemModule, UserModuleAccess
from app.shared.constants import ModuleAccessStatus, ModuleCode
from tests.integration.api.coaching_test_support import COACH_MODULES, COACHING_URL, bind_relationship, login_user
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserCredentials, ApiUserFactory

_COACH_LOG_MODULES = frozenset({ModuleCode.FITNESS_COACHING, ModuleCode.WORKOUT_LOG})
_TRAINEE_MODULES = frozenset({ModuleCode.WORKOUT_LOG, ModuleCode.EXERCISE_LIB})
_FORBIDDEN_KEYS = {"user_id", "client_uuid", "updated_at", "deleted_at"}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_list_trainee_logs_given_coach_without_workout_log_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=COACH_MODULES)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)

    response = await _list_logs(async_client, coach_token, relationship_id)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 WORKOUT_LOG 模組的權限"


async def test_list_trainee_logs_given_active_relationship_will_share_full_history_with_note_and_title(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    older = await _create_log(async_client, trainee_token, "綁定前推胸日", "綁定前的備註", "2026-01-10T01:00:00+00:00")
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    newer = await _create_log(async_client, trainee_token, "綁定後腿日", "綁定後的備註", "2026-06-15T01:00:00+00:00")

    response = await _list_logs(async_client, coach_token, relationship_id)

    assert response.status_code == 200
    page = response.json()["data"]
    assert [item["id"] for item in page["items"]] == [newer["id"], older["id"]]
    assert page["total"] == 2
    first = page["items"][0]
    assert (first["title"], first["note"]) == ("綁定後腿日", "綁定後的備註")
    assert first["total_volume"] == 1200.0
    assert not _FORBIDDEN_KEYS & set(first)
    [workout_set] = first["sets"]
    assert workout_set["exercise_name"] == "深蹲" and workout_set["weight"] == 120.0
    assert not {"id", "session_id", "exercise_id"} & set(workout_set)


async def test_list_trainee_logs_given_keyword_and_date_filters_will_stay_within_trainee_scope(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    _, other_trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    by_note = await _create_log(async_client, trainee_token, "日常", "今天膝蓋有點痛", "2026-03-01T01:00:00+00:00")
    await _create_log(async_client, trainee_token, "日常", "狀態很好", "2026-04-01T01:00:00+00:00")
    await _create_log(async_client, other_trainee_token, "日常", "膝蓋痛的別人", "2026-03-02T01:00:00+00:00")

    by_keyword = await _list_logs(async_client, coach_token, relationship_id, keyword="膝蓋")
    by_date = await _list_logs(
        async_client, coach_token, relationship_id, start_date="2026-03-01", end_date="2026-03-31"
    )
    invalid_range = await _list_logs(
        async_client, coach_token, relationship_id, start_date="2026-05-01", end_date="2026-04-01"
    )

    assert [item["id"] for item in by_keyword.json()["data"]["items"]] == [by_note["id"]]
    assert by_keyword.json()["data"]["total"] == 1
    assert [item["id"] for item in by_date.json()["data"]["items"]] == [by_note["id"]]
    assert invalid_range.status_code == 422


async def test_get_trainee_log_given_other_users_or_deleted_session_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    _, other_trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    own = await _create_log(async_client, trainee_token, "我的", "n", "2026-03-01T01:00:00+00:00")
    deleted = await _create_log(async_client, trainee_token, "刪掉的", "n", "2026-03-02T01:00:00+00:00")
    others = await _create_log(async_client, other_trainee_token, "別人的", "n", "2026-03-03T01:00:00+00:00")
    await async_client.delete(f"/v1/workout-logs/{deleted['id']}", headers=auth_headers(trainee_token))

    found = await _get_log(async_client, coach_token, relationship_id, own["id"])
    cross = await _get_log(async_client, coach_token, relationship_id, others["id"])
    gone = await _get_log(async_client, coach_token, relationship_id, deleted["id"])

    assert found.status_code == 200 and found.json()["data"]["id"] == own["id"]
    assert (cross.status_code, gone.status_code) == (404, 404)


async def test_trainee_logs_given_non_coach_participants_or_ended_relationship_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES | COACH_MODULES)
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    _, other_coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    log = await _create_log(async_client, trainee_token, "我的", "n", "2026-03-01T01:00:00+00:00")

    as_trainee = await _list_logs(async_client, trainee_token, relationship_id)
    as_other_coach = await _list_logs(async_client, other_coach_token, relationship_id)
    detail_as_other = await _get_log(async_client, other_coach_token, relationship_id, log["id"])
    await async_client.post(f"{COACHING_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))
    after_end = await _list_logs(async_client, coach_token, relationship_id)
    detail_after_end = await _get_log(async_client, coach_token, relationship_id, log["id"])

    statuses = [r.status_code for r in (as_trainee, as_other_coach, detail_as_other, after_end, detail_after_end)]
    assert statuses == [404] * 5


async def test_trainee_logs_given_coach_module_revoked_will_reject_even_with_active_relationship(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    await _set_module_status(
        transactional_session_factory, coach, ModuleCode.FITNESS_COACHING, ModuleAccessStatus.REVOKED
    )
    fresh_coach_token = await async_login(async_client, coach)

    response = await _list_logs(async_client, fresh_coach_token, relationship_id)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 FITNESS_COACHING 模組的權限"
    still_active = await async_client.get(
        f"{COACHING_URL}/relationships/{relationship_id}", headers=auth_headers(fresh_coach_token)
    )
    assert still_active.json()["data"]["is_active"] is True


async def test_trainee_logs_given_trainee_workout_log_module_revoked_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    trainee, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    await _set_module_status(transactional_session_factory, trainee, ModuleCode.WORKOUT_LOG, ModuleAccessStatus.REVOKED)

    response = await _list_logs(async_client, coach_token, relationship_id)

    assert response.status_code == 403
    assert response.json()["message"] == "學員目前無法分享訓練紀錄"


async def test_trainee_logs_given_deactivated_trainee_will_deny_list_and_detail(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_LOG_MODULES)
    trainee, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    log = await _create_log(async_client, trainee_token, "私人標題", "私人備註", "2026-01-01T00:00:00Z")
    await api_user_factory.set_active(trainee.user_id, is_active=False)

    for response in (
        await _list_logs(async_client, coach_token, relationship_id),
        await _get_log(async_client, coach_token, relationship_id, log["id"]),
    ):
        assert response.status_code == 403
        assert response.json()["message"] == "學員目前無法分享訓練紀錄"


# ── helpers ──────────────────────────────────────────────────────────────────


async def _list_logs(client: AsyncClient, token: str, relationship_id: int, **query: str) -> Response:
    return await client.get(
        f"{COACHING_URL}/relationships/{relationship_id}/workout-logs", headers=auth_headers(token), params=query
    )


async def _get_log(client: AsyncClient, token: str, relationship_id: int, session_id: int) -> Response:
    return await client.get(
        f"{COACHING_URL}/relationships/{relationship_id}/workout-logs/{session_id}", headers=auth_headers(token)
    )


async def _create_log(client: AsyncClient, token: str, title: str, note: str, start_time: str) -> dict[str, Any]:
    """學員建立一筆含一組深蹲（120kg × 10 次）的訓練紀錄。"""
    headers = auth_headers(token)
    exercise = await client.post("/v1/exercises/", headers=headers, json={"name": "深蹲", "part": "腿"})
    assert exercise.status_code == 200
    response = await client.post(
        "/v1/workout-logs/",
        headers=headers,
        json={
            "title": title,
            "note": note,
            "start_time": start_time,
            "sets": [{"exercise_id": exercise.json()["data"]["id"], "weight": "120", "reps": 10}],
        },
    )
    assert response.status_code == 200
    return cast(dict[str, Any], response.json()["data"])


async def _set_module_status(
    factory: AsyncSessionFactory,
    user: ApiUserCredentials,
    module_code: ModuleCode,
    status: ModuleAccessStatus,
) -> None:
    async with factory() as session:
        module_id = await session.scalar(select(SystemModule.id).where(SystemModule.code == module_code.value))
        await session.execute(
            update(UserModuleAccess)
            .where(UserModuleAccess.user_id == user.user_id, UserModuleAccess.module_id == module_id)
            .values(status=status)
        )
        await session.commit()
