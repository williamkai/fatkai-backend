"""Coaching 授權邊界 API 整合測試：特別安排越權、他人模板、缺 EXERCISE_LIB、維護模式。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.database.redis import redis_manager
from app.features.coaching.constants import INVITATION_MAX_PENDING
from app.shared.constants import DISABLED_MODULES_KEY, ModuleCode
from app.utils.date_utils import today_tpe
from tests.integration.api.coaching_test_support import (
    COACH_MODULES,
    COACHING_URL,
    bind_relationship,
    create_invitation,
    create_public_exercise,
    login_user,
)
from tests.support.api_client import auth_headers
from tests.utility.factory import ApiUserFactory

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


def _content(exercise_id: int) -> dict[str, Any]:
    return {"title": "授權測試", "sets": [{"exercise_id": exercise_id, "reps": 5}]}


async def test_override_given_other_coach_or_ended_relationship_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, other_coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "越權特別動作")
    created = await async_client.post(
        f"{COACHING_URL}/relationships/{relationship_id}/overrides",
        headers=auth_headers(coach_token),
        json={"override_date": str(today_tpe() + timedelta(days=1)), "content": _content(exercise_id)},
    )
    url = f"{COACHING_URL}/overrides/{created.json()['data']['id']}"
    other = auth_headers(other_coach_token)

    by_other = [
        await async_client.get(url, headers=other),
        await async_client.patch(url, headers=other, json={"content": _content(exercise_id)}),
        await async_client.delete(url, headers=other),
    ]
    await async_client.post(f"{COACHING_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))
    after_end = [
        await async_client.patch(url, headers=auth_headers(coach_token), json={"content": _content(exercise_id)}),
        await async_client.delete(url, headers=auth_headers(coach_token)),
    ]

    assert [r.status_code for r in by_other] == [404, 404, 404]
    assert [r.status_code for r in after_end] == [404, 404]


async def test_program_and_override_given_other_coachs_template_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, other_coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    relationship_id = await bind_relationship(async_client, coach_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, other_coach_token, "他人模板動作")
    template = await async_client.post(
        f"{COACHING_URL}/templates", headers=auth_headers(other_coach_token), json=_content(exercise_id)
    )
    template_id = template.json()["data"]["id"]

    program = await async_client.put(
        f"{COACHING_URL}/relationships/{relationship_id}/program",
        headers=auth_headers(coach_token),
        json={"days": [{"weekday": 1, "from_template_id": template_id}]},
    )
    override = await async_client.post(
        f"{COACHING_URL}/relationships/{relationship_id}/overrides",
        headers=auth_headers(coach_token),
        json={"override_date": str(today_tpe() + timedelta(days=1)), "from_template_id": template_id},
    )

    assert (program.status_code, override.status_code) == (404, 404)


async def test_program_and_override_writes_given_coach_without_exercise_lib_will_return_forbidden(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    _, trainee_token = await login_user(async_client, api_user_factory, modules=_TRAINEE)
    _, no_lib_token = await login_user(async_client, api_user_factory, modules=COACH_MODULES)
    relationship_id = await bind_relationship(async_client, no_lib_token, trainee_token)
    exercise_id, _ = await create_public_exercise(async_client, coach_token, "缺動作庫動作")

    program = await async_client.put(
        f"{COACHING_URL}/relationships/{relationship_id}/program",
        headers=auth_headers(no_lib_token),
        json={"days": [{"weekday": 1, "content": _content(exercise_id)}]},
    )
    override = await async_client.post(
        f"{COACHING_URL}/relationships/{relationship_id}/overrides",
        headers=auth_headers(no_lib_token),
        json={"override_date": str(today_tpe() + timedelta(days=1)), "content": _content(exercise_id)},
    )

    assert (program.status_code, override.status_code) == (403, 403)


async def test_coach_routes_given_module_in_maintenance_will_return_unavailable_but_invitation_list_still_works(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=_COACH_FULL)
    async with redis_manager.get_client() as redis:
        await redis.sadd(DISABLED_MODULES_KEY, ModuleCode.FITNESS_COACHING.value)
    headers = auth_headers(coach_token)

    templates = await async_client.get(f"{COACHING_URL}/templates", headers=headers)
    created = await async_client.post(f"{COACHING_URL}/invitations", headers=headers)
    invitations = await async_client.get(f"{COACHING_URL}/invitations", headers=headers)

    assert (templates.status_code, created.status_code) == (503, 503)
    assert invitations.status_code == 200


async def test_invitation_create_given_pending_at_limit_will_conflict_until_one_is_revoked(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await login_user(async_client, api_user_factory, modules=COACH_MODULES)
    first = await create_invitation(async_client, coach_token)
    for _ in range(INVITATION_MAX_PENDING - 1):
        assert (await create_invitation(async_client, coach_token)).status_code == 200

    over_limit = await create_invitation(async_client, coach_token)
    revoked = await async_client.post(
        f"{COACHING_URL}/invitations/{first.json()['data']['id']}/revoke", headers=auth_headers(coach_token)
    )
    after_revoke = await create_invitation(async_client, coach_token)

    assert over_limit.status_code == 409
    assert over_limit.json()["code"] == "RES_CONFLICT"
    assert revoked.status_code == 200
    assert after_revoke.status_code == 200
