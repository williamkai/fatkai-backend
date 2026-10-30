from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from app.features.coaching.models import TrainingOverride
from app.features.user.models import SystemModule, UserModuleAccess
from app.shared.constants import ModuleAccessStatus, ModuleCode
from app.utils.date_utils import today_tpe
from tests.integration.api.coaching_test_support import (
    COACH_MODULES,
    COACHING_URL,
    bind_relationship,
    create_public_exercise,
    login_user,
)
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserCredentials, ApiUserFactory

_COACH_FULL = COACH_MODULES | {ModuleCode.EXERCISE_LIB}
_TRAINEE = frozenset({ModuleCode.WORKOUT_LOG})

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


def _content(exercise_id: int, *, title: str = "胸推日", note: str | None = None, reps: int = 8) -> dict[str, Any]:
    return {
        "title": title,
        "note": note,
        "sets": [
            {"exercise_id": exercise_id, "reps": reps, "weight": "60", "rpe": "7.5", "rest_seconds": 90, "note": "穩"},
            {"exercise_id": exercise_id, "reps": reps, "weight": "62.5"},
        ],
    }


async def _post(client: AsyncClient, token: str, path: str, body: dict[str, Any]) -> Response:
    return await client.post(f"{COACHING_URL}{path}", headers=auth_headers(token), json=body)


async def _create_template(client: AsyncClient, token: str, content: dict[str, Any]) -> dict[str, Any]:
    response = await _post(client, token, "/templates", content)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json()["data"])


async def _put_program(client: AsyncClient, token: str, relationship_id: int, days: list[dict[str, Any]]) -> Response:
    return await client.put(
        f"{COACHING_URL}/relationships/{relationship_id}/program", headers=auth_headers(token), json={"days": days}
    )


async def _my_training(client: AsyncClient, token: str, **query: str) -> Response:
    return await client.get(f"{COACHING_URL}/my-training", headers=auth_headers(token), params=query)


# ── 模板 ─────────────────────────────────────────────────────────────────────


async def test_template_lifecycle_given_coach_will_create_list_patch_with_version_and_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, other_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "模板臥推")
    created = await _create_template(async_client, coach_token, _content(exercise_id, title="推日"))
    url = f"{COACHING_URL}/templates/{created['id']}"

    listed = await async_client.get(f"{COACHING_URL}/templates?keyword=推", headers=auth_headers(coach_token))
    patched = await async_client.patch(
        url,
        headers=auth_headers(coach_token),
        json={"expected_version": 1, "title": "新推日", "sets": [{"exercise_id": exercise_id, "reps": 5}]},
    )
    stale = await async_client.patch(
        url, headers=auth_headers(coach_token), json={"expected_version": 1, "title": "過期寫入"}
    )
    others_view = await async_client.get(url, headers=auth_headers(other_token))
    deleted = await async_client.delete(url, headers=auth_headers(coach_token))
    after_delete = await async_client.get(url, headers=auth_headers(coach_token))

    assert created["version"] == 1 and len(created["sets"]) == 2
    assert created["sets"][0]["exercise_name"] == "模板臥推" and created["sets"][0]["weight"] == 60.0
    [summary] = listed.json()["data"]["items"]
    assert (summary["title"], summary["set_count"]) == ("推日", 2)
    assert patched.json()["data"]["version"] == 2 and len(patched.json()["data"]["sets"]) == 1
    assert patched.json()["data"]["title"] == "新推日"
    assert stale.status_code == 409
    assert others_view.status_code == 404
    assert deleted.json()["data"] is True and after_delete.status_code == 404


async def test_template_create_given_private_fork_missing_exercise_or_missing_module_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, no_lib_token = await login_user(async_client, api_user_factory, modules=COACH_MODULES)
    public_id, fork_id = await create_public_exercise(async_client, coach_token, "只能用公開")

    private_fork = await _post(async_client, coach_token, "/templates", _content(fork_id))
    missing = await _post(async_client, coach_token, "/templates", _content(999_999_999))
    no_exercise_lib = await _post(async_client, no_lib_token, "/templates", _content(public_id))
    too_many_reps = await _post(async_client, coach_token, "/templates", _content(public_id, reps=0))

    assert (private_fork.status_code, missing.status_code) == (400, 400)
    assert no_exercise_lib.status_code == 403
    assert no_exercise_lib.json()["message"] == "您沒有 EXERCISE_LIB 模組的權限"
    assert too_many_reps.status_code == 422


# ── 週期計畫 ─────────────────────────────────────────────────────────────────


async def test_program_given_template_copy_will_be_snapshot_unaffected_by_template_edit_or_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "快照深蹲", "腿")
    template = await _create_template(async_client, coach_token, _content(exercise_id, title="腿日"))

    put = await _put_program(
        async_client,
        coach_token,
        relationship_id,
        [
            {"weekday": 1, "from_template_id": template["id"]},
            {"weekday": 3, "content": {"note": "有氧 30 分鐘"}},
        ],
    )
    await async_client.patch(
        f"{COACHING_URL}/templates/{template['id']}",
        headers=auth_headers(coach_token),
        json={"expected_version": 1, "sets": [{"exercise_id": exercise_id, "reps": 1}]},
    )
    await async_client.delete(f"{COACHING_URL}/templates/{template['id']}", headers=auth_headers(coach_token))
    got = await async_client.get(
        f"{COACHING_URL}/relationships/{relationship_id}/program", headers=auth_headers(coach_token)
    )

    assert put.status_code == 200, put.text
    days = {day["weekday"]: day for day in got.json()["data"]["days"]}
    assert sorted(days) == [1, 3]
    assert (days[1]["title"], len(days[1]["sets"]), days[1]["sets"][0]["reps"]) == ("腿日", 2, 8)
    assert (days[3]["note"], days[3]["sets"]) == ("有氧 30 分鐘", [])


async def test_program_given_replace_and_patch_will_keep_single_active_program_and_check_version(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "計畫硬舉", "背")
    url = f"{COACHING_URL}/relationships/{relationship_id}/program"
    first = await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": 2, "content": _content(exercise_id)}]
    )
    second = await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": 5, "content": _content(exercise_id)}]
    )

    patched = await async_client.patch(
        url,
        headers=auth_headers(coach_token),
        json={
            "expected_version": 2,
            "days": [
                {"weekday": 5, "content": _content(exercise_id, title="加重", reps=3)},
                {"weekday": 6, "content": _content(exercise_id, title="新增")},
            ],
        },
    )
    stale = await async_client.patch(
        url, headers=auth_headers(coach_token), json={"expected_version": 1, "days": [{"weekday": 6, "content": {}}]}
    )
    cleared = await async_client.patch(
        url, headers=auth_headers(coach_token), json={"expected_version": 3, "days": [{"weekday": 6, "content": {}}]}
    )

    assert first.json()["data"]["id"] != second.json()["data"]["id"]
    assert [day["weekday"] for day in second.json()["data"]["days"]] == [5]
    assert first.json()["data"]["version"] == 1 and second.json()["data"]["version"] == 2
    days = {day["weekday"]: day for day in patched.json()["data"]["days"]}
    assert patched.json()["data"]["version"] == 3 and sorted(days) == [5, 6]
    assert (days[5]["title"], days[5]["sets"][0]["reps"]) == ("加重", 3)
    assert stale.status_code == 409
    assert [day["weekday"] for day in cleared.json()["data"]["days"]] == [5]
    assert cleared.json()["data"]["version"] == 4


async def test_program_given_delete_then_recreate_will_keep_version_increasing_and_reject_stale_patch(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "ABA 深蹲", "腿")
    url = f"{COACHING_URL}/relationships/{relationship_id}/program"
    day = [{"weekday": 1, "content": _content(exercise_id)}]

    first = await _put_program(async_client, coach_token, relationship_id, day)
    deleted = await async_client.delete(url, headers=auth_headers(coach_token))
    second = await _put_program(async_client, coach_token, relationship_id, day)
    rest_day = [{"weekday": 6, "content": {}}]
    stale = await async_client.patch(
        url, headers=auth_headers(coach_token), json={"expected_version": 1, "days": rest_day}
    )
    fresh = await async_client.patch(
        url, headers=auth_headers(coach_token), json={"expected_version": 2, "days": rest_day}
    )

    assert first.json()["data"]["version"] == 1
    assert deleted.status_code == 200
    assert second.json()["data"]["version"] == 2
    assert stale.status_code == 409
    assert fresh.status_code == 200 and fresh.json()["data"]["version"] == 3


async def test_program_given_duplicate_weekdays_or_both_sources_will_return_validation_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)

    duplicate = await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": 1, "content": {}}, {"weekday": 1, "content": {}}]
    )
    both = await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": 1, "content": {}, "from_template_id": 1}]
    )
    out_of_range = await _put_program(async_client, coach_token, relationship_id, [{"weekday": 8, "content": {}}])

    assert (duplicate.status_code, both.status_code, out_of_range.status_code) == (422, 422, 422)


async def test_program_given_other_coach_or_ended_relationship_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, other_coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "越權動作")
    day = {"weekday": 1, "content": _content(exercise_id)}

    by_other = await _put_program(async_client, other_coach_token, relationship_id, [day])
    await _put_program(async_client, coach_token, relationship_id, [day])
    await async_client.post(f"{COACHING_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))
    after_end_put = await _put_program(async_client, coach_token, relationship_id, [day])
    after_end_get = await async_client.get(
        f"{COACHING_URL}/relationships/{relationship_id}/program", headers=auth_headers(coach_token)
    )
    after_end_delete = await async_client.delete(
        f"{COACHING_URL}/relationships/{relationship_id}/program", headers=auth_headers(coach_token)
    )

    statuses = [r.status_code for r in (by_other, after_end_put, after_end_get, after_end_delete)]
    assert statuses == [404, 404, 404, 404]
    mine = await _my_training(async_client, trainee_token, date=str(today_tpe()))
    assert mine.json()["data"]["days"][0]["entries"] == []


# ── 特別安排 ─────────────────────────────────────────────────────────────────


async def test_override_given_rules_will_reject_past_duplicate_and_allow_update_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "特別動作")
    url = f"{COACHING_URL}/relationships/{relationship_id}/overrides"
    tomorrow = today_tpe() + timedelta(days=1)

    past = await _post(
        async_client,
        coach_token,
        f"/relationships/{relationship_id}/overrides",
        {"override_date": str(today_tpe() - timedelta(days=1)), "content": _content(exercise_id)},
    )
    created = await _post(
        async_client,
        coach_token,
        f"/relationships/{relationship_id}/overrides",
        {"override_date": str(tomorrow), "content": _content(exercise_id, note="本週腰痛，改輕量")},
    )
    duplicate = await _post(
        async_client,
        coach_token,
        f"/relationships/{relationship_id}/overrides",
        {"override_date": str(tomorrow), "content": _content(exercise_id)},
    )
    override_id = created.json()["data"]["id"]
    moved = await async_client.patch(
        f"{COACHING_URL}/overrides/{override_id}",
        headers=auth_headers(coach_token),
        json={"override_date": str(tomorrow + timedelta(days=1))},
    )
    listed = await async_client.get(f"{url}?from_date={tomorrow}", headers=auth_headers(coach_token))
    async with transactional_session_factory() as session:
        await session.execute(
            update(TrainingOverride)
            .where(TrainingOverride.id == override_id)
            .values(override_date=today_tpe() - timedelta(days=2))
        )
        await session.commit()
    edit_past = await async_client.patch(
        f"{COACHING_URL}/overrides/{override_id}",
        headers=auth_headers(coach_token),
        json={"content": _content(exercise_id)},
    )
    deleted = await async_client.delete(f"{COACHING_URL}/overrides/{override_id}", headers=auth_headers(coach_token))

    assert (past.status_code, duplicate.status_code) == (400, 409)
    assert created.json()["data"]["note"] == "本週腰痛，改輕量"
    assert moved.json()["data"]["override_date"] == str(tomorrow + timedelta(days=1))
    assert [item["set_count"] for item in listed.json()["data"]["items"]] == [2]
    assert edit_past.status_code == 400
    assert deleted.json()["data"] is True


async def test_override_given_program_weekday_source_will_copy_that_day_and_require_program(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "複製動作")
    tomorrow = today_tpe() + timedelta(days=1)
    path = f"/relationships/{relationship_id}/overrides"
    body = {"override_date": str(tomorrow), "from_program_weekday": 2}

    without_program = await _post(async_client, coach_token, path, body)
    await _put_program(async_client, coach_token, relationship_id, [{"weekday": 2, "content": _content(exercise_id)}])
    copied = await _post(async_client, coach_token, path, body)
    both_sources = await _post(async_client, coach_token, path, {**body, "content": {}})

    assert without_program.status_code == 404
    assert copied.status_code == 200 and len(copied.json()["data"]["sets"]) == 2
    assert both_sources.status_code == 422


# ── 學員端 my-training / workout-draft ───────────────────────────────────────


async def test_my_training_given_override_and_program_will_replace_whole_day_and_list_each_coach(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_a_token = await login_user(async_client, api_user_factory, nickname="教練A", modules=_COACH_FULL)
    _, coach_b_token = await login_user(async_client, api_user_factory, nickname="教練B", modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    rel_a = await bind_relationship(async_client, coach_a_token, trainee_token)
    await bind_relationship(async_client, coach_b_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_a_token, "週期動作")
    tomorrow = today_tpe() + timedelta(days=1)
    await _put_program(
        async_client,
        coach_a_token,
        rel_a,
        [{"weekday": d, "content": _content(exercise_id, title=f"週期{d}")} for d in range(1, 8)],
    )
    await _post(
        async_client,
        coach_a_token,
        f"/relationships/{rel_a}/overrides",
        {
            "override_date": str(tomorrow),
            "content": {"title": "特別日", "note": "比賽前減量", "sets": [{"exercise_id": exercise_id, "reps": 3}]},
        },
    )

    on_override = await _my_training(async_client, trainee_token, date=str(tomorrow))
    on_program = await _my_training(async_client, trainee_token, date=str(today_tpe()))
    week = await _my_training(async_client, trainee_token, week_of=str(tomorrow))

    [day] = on_override.json()["data"]["days"]
    entries = {entry["coach"]["nickname"]: entry for entry in day["entries"]}
    assert sorted(entries) == ["教練A", "教練B"]
    assert (entries["教練A"]["source"], entries["教練A"]["title"], entries["教練A"]["note"]) == (
        "override",
        "特別日",
        "比賽前減量",
    )
    assert len(entries["教練A"]["sets"]) == 1
    assert (entries["教練B"]["source"], entries["教練B"]["sets"]) == ("none", [])
    program_entry = next(
        e for e in on_program.json()["data"]["days"][0]["entries"] if e["coach"]["nickname"] == "教練A"
    )
    assert program_entry["source"] == "program" and len(program_entry["sets"]) == 2
    week_days = week.json()["data"]["days"]
    assert len(week_days) == 7 and week_days[0]["weekday"] == 1 and week_days[6]["weekday"] == 7


async def test_my_training_given_invalid_params_or_missing_module_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    _, no_module_token = await login_user(async_client, api_user_factory)
    today = str(today_tpe())

    both = await _my_training(async_client, trainee_token, date=today, week_of=today)
    no_module = await _my_training(async_client, no_module_token)
    default_today = await _my_training(async_client, trainee_token)
    extreme_week = await _my_training(async_client, trainee_token, week_of="9999-12-31")
    extreme_draft = await async_client.get(
        f"{COACHING_URL}/my-training/workout-draft",
        headers=auth_headers(trainee_token),
        params={"relationship_id": "1", "date": "9999-12-31", "program_weekday": "7"},
    )

    assert both.status_code == 400
    assert no_module.status_code == 403
    assert (extreme_week.status_code, extreme_draft.status_code) == (422, 422)
    assert default_today.json()["data"]["start_date"] == today


async def test_my_training_given_coach_module_revoked_will_still_serve_trainee_and_stop_after_end(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "停權後動作")
    await _put_program(
        async_client,
        coach_token,
        relationship_id,
        [{"weekday": d, "content": _content(exercise_id)} for d in range(1, 8)],
    )
    await _revoke_module(transactional_session_factory, coach, ModuleCode.FITNESS_COACHING)
    fresh_coach_token = await async_login(async_client, coach)

    served = await _my_training(async_client, trainee_token)
    coach_blocked = await _put_program(async_client, fresh_coach_token, relationship_id, [])
    await async_client.post(f"{COACHING_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))
    after_end = await _my_training(async_client, trainee_token)

    assert len(served.json()["data"]["days"][0]["entries"][0]["sets"]) == 2
    assert coach_blocked.status_code == 403
    assert after_end.json()["data"]["days"][0]["entries"] == []


async def test_workout_draft_given_deleted_exercise_will_skip_it_and_list_name(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    keep_id, _ = await create_public_exercise(async_client, coach_token, "保留動作")
    drop_id, _ = await create_public_exercise(async_client, coach_token, "即將刪除", "背")
    content = {
        "title": "混合日",
        "sets": [{"exercise_id": keep_id, "reps": 5, "weight": "40"}, {"exercise_id": drop_id, "reps": 6}],
    }
    await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": d, "content": content} for d in range(1, 8)]
    )
    await async_client.delete(f"/v1/exercises/{drop_id}", headers=auth_headers(coach_token))

    mine = await _my_training(async_client, trainee_token)
    draft = await async_client.get(
        f"{COACHING_URL}/my-training/workout-draft",
        headers=auth_headers(trainee_token),
        params={"relationship_id": relationship_id},
    )

    flags = {
        item["exercise_name"]: item["exercise_available"]
        for item in mine.json()["data"]["days"][0]["entries"][0]["sets"]
    }
    assert flags == {"保留動作": True, "即將刪除": False}
    data = draft.json()["data"]
    assert [item["exercise_name"] for item in data["sets"]] == ["保留動作"]
    assert data["sets"][0]["weight"] == 40.0 and data["unavailable_exercises"] == ["即將刪除"]
    assert data["title"] == "混合日" and data["source"] == "program"


async def test_workout_draft_given_program_weekday_and_foreign_relationship_will_follow_rules(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL | _TRAINEE)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    _, stranger_token = await login_user(async_client, api_user_factory, modules=_TRAINEE | COACH_MODULES)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "草稿動作")
    await _put_program(
        async_client, coach_token, relationship_id, [{"weekday": 4, "content": _content(exercise_id, title="週四")}]
    )
    tomorrow = today_tpe() + timedelta(days=1)
    await _post(
        async_client,
        coach_token,
        f"/relationships/{relationship_id}/overrides",
        {
            "override_date": str(tomorrow),
            "content": {"title": "特別", "sets": [{"exercise_id": exercise_id, "reps": 1}]},
        },
    )
    url = f"{COACHING_URL}/my-training/workout-draft"

    weekday_draft = await async_client.get(
        url,
        headers=auth_headers(trainee_token),
        params={"relationship_id": relationship_id, "date": str(tomorrow), "program_weekday": 4},
    )
    dated_draft = await async_client.get(
        url, headers=auth_headers(trainee_token), params={"relationship_id": relationship_id, "date": str(tomorrow)}
    )
    foreign = await async_client.get(
        url, headers=auth_headers(stranger_token), params={"relationship_id": relationship_id}
    )
    as_coach = await async_client.get(
        url, headers=auth_headers(coach_token), params={"relationship_id": relationship_id}
    )

    assert (weekday_draft.json()["data"]["title"], weekday_draft.json()["data"]["source"]) == ("週四", "program")
    assert (dated_draft.json()["data"]["title"], dated_draft.json()["data"]["source"]) == ("特別", "override")
    assert foreign.status_code == 404
    assert as_coach.status_code == 404


async def _revoke_module(factory: AsyncSessionFactory, user: ApiUserCredentials, module_code: ModuleCode) -> None:
    async with factory() as session:
        module_id = await session.scalar(select(SystemModule.id).where(SystemModule.code == module_code.value))
        await session.execute(
            update(UserModuleAccess)
            .where(UserModuleAccess.user_id == user.user_id, UserModuleAccess.module_id == module_id)
            .values(status=ModuleAccessStatus.REVOKED)
        )
        await session.commit()
