from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from app.database.redis import redis_manager
from app.features.coaching.constants import COACHING_CONSENT_VERSION
from app.features.coaching.models import CoachingInvitation, CoachingRelationship
from app.features.user.models import SystemModule, UserModuleAccess
from app.shared.constants import DISABLED_MODULES_KEY, ModuleAccessStatus, ModuleCode
from app.utils.date_utils import now_utc
from tests.integration.api.coaching_test_support import (
    COACH_MODULES as _COACH_MODULES,
)
from tests.integration.api.coaching_test_support import (
    accept_invitation as _accept,
)
from tests.integration.api.coaching_test_support import (
    bind_relationship as _bind,
)
from tests.integration.api.coaching_test_support import (
    create_invitation as _create_invitation,
)
from tests.integration.api.coaching_test_support import (
    login_user as _login,
)
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserCredentials, ApiUserFactory

_URL = "/v1/coaching"
_INVALID = "邀請連結無效"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_create_invitation_given_user_without_coach_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    user = await api_user_factory.create()
    token = await async_login(async_client, user)

    response = await _create_invitation(async_client, token)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 FITNESS_COACHING 模組的權限"


async def test_create_invitation_given_coach_will_show_token_once_and_list_without_token(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach = await api_user_factory.create(module_codes=_COACH_MODULES)
    token = await async_login(async_client, coach)

    created = (await _create_invitation(async_client, token)).json()["data"]
    listed = await async_client.get(f"{_URL}/invitations", headers=auth_headers(token))

    assert (created["status"], created["consent_version"]) == ("pending", COACHING_CONSENT_VERSION)
    assert len(created["token"]) >= 32
    items = listed.json()["data"]["items"]
    assert [item["id"] for item in items] == [created["id"]]
    assert all("token" not in item for item in items)
    async with transactional_session_factory() as session:
        stored = await session.get(CoachingInvitation, created["id"])
    assert stored is not None
    assert stored.token_hash != created["token"]
    assert len(stored.token_hash) == 64


async def test_accept_invitation_given_trainee_without_any_module_will_create_relationship_for_both_sides(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    coach, coach_token = await _login(async_client, api_user_factory, nickname="阿教練", modules=_COACH_MODULES)
    trainee, trainee_token = await _login(async_client, api_user_factory, nickname="小學員")
    created = (await _create_invitation(async_client, coach_token)).json()["data"]

    preview = await _preview(async_client, trainee_token, created["token"])
    accepted = await _accept(async_client, trainee_token, created["token"])

    assert preview.status_code == 200
    preview_data = preview.json()["data"]
    assert preview_data["coach"]["nickname"] == "阿教練"
    assert preview_data["consent_version"] == COACHING_CONSENT_VERSION
    assert any("全部" in item and "綁定之前" in item for item in preview_data["consent_items"])
    assert accepted.status_code == 200
    relationship = accepted.json()["data"]
    assert (relationship["my_role"], relationship["is_active"]) == ("trainee", True)
    assert relationship["counterpart"]["nickname"] == "阿教練"
    as_coach = await _list_relationships(async_client, coach_token, "as=coach")
    as_trainee = await _list_relationships(async_client, trainee_token, "as=trainee")
    wrong_side = await _list_relationships(async_client, trainee_token, "as=coach")
    assert [item["id"] for item in as_coach] == [relationship["id"]]
    assert as_coach[0]["counterpart"]["nickname"] == "小學員"
    assert [item["id"] for item in as_trainee] == [relationship["id"]]
    assert wrong_side == []
    listed = await async_client.get(f"{_URL}/invitations?status=accepted", headers=auth_headers(coach_token))
    assert [item["relationship_id"] for item in listed.json()["data"]["items"]] == [relationship["id"]]
    assert trainee.user_id != coach.user_id


async def test_accept_invitation_given_same_trainee_resend_will_return_original_and_other_user_will_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    _, thief_token = await _login(async_client, api_user_factory)
    token = (await _create_invitation(async_client, coach_token)).json()["data"]["token"]

    first = await _accept(async_client, trainee_token, token)
    replay = await _accept(async_client, trainee_token, token)
    stolen = await _accept(async_client, thief_token, token)
    stolen_preview = await _preview(async_client, thief_token, token)

    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == first.json()["data"]["id"]
    for rejected in (stolen, stolen_preview):
        assert rejected.status_code == 404
        assert rejected.json()["message"] == _INVALID


async def test_accept_invitation_given_unknown_revoked_or_expired_token_will_return_same_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    revoked = (await _create_invitation(async_client, coach_token)).json()["data"]
    expired = (await _create_invitation(async_client, coach_token)).json()["data"]
    await async_client.post(f"{_URL}/invitations/{revoked['id']}/revoke", headers=auth_headers(coach_token))
    await _expire_invitation(transactional_session_factory, expired["id"])

    responses = [
        await _accept(async_client, trainee_token, "x" * 43),
        await _accept(async_client, trainee_token, revoked["token"]),
        await _accept(async_client, trainee_token, expired["token"]),
        await _preview(async_client, trainee_token, expired["token"]),
    ]

    assert [response.status_code for response in responses] == [404, 404, 404, 404]
    assert {response.json()["message"] for response in responses} == {_INVALID}
    listed = await async_client.get(f"{_URL}/invitations", headers=auth_headers(coach_token))
    statuses = {item["id"]: item["status"] for item in listed.json()["data"]["items"]}
    assert (statuses[revoked["id"]], statuses[expired["id"]]) == ("revoked", "expired")


async def test_accept_invitation_given_own_invitation_will_reject_without_consuming(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    created = (await _create_invitation(async_client, coach_token)).json()["data"]

    response = await _accept(async_client, coach_token, created["token"])

    assert response.status_code == 400
    listed = await async_client.get(f"{_URL}/invitations?status=pending", headers=auth_headers(coach_token))
    assert [item["id"] for item in listed.json()["data"]["items"]] == [created["id"]]


async def test_accept_invitation_given_stale_consent_version_will_return_conflict(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    token = (await _create_invitation(async_client, coach_token)).json()["data"]["token"]

    response = await _accept(async_client, trainee_token, token, consent_version=COACHING_CONSENT_VERSION + 1)

    assert response.status_code == 409


async def test_accept_invitation_given_existing_active_pair_will_conflict_and_keep_invitation_pending(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    first = (await _create_invitation(async_client, coach_token)).json()["data"]
    second = (await _create_invitation(async_client, coach_token)).json()["data"]
    await _accept(async_client, trainee_token, first["token"])

    response = await _accept(async_client, trainee_token, second["token"])

    assert response.status_code == 409
    listed = await async_client.get(f"{_URL}/invitations?status=pending", headers=auth_headers(coach_token))
    assert [item["id"] for item in listed.json()["data"]["items"]] == [second["id"]]


async def test_accept_invitation_given_coach_module_revoked_will_not_found_and_keep_invitation_pending(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    created = (await _create_invitation(async_client, coach_token)).json()["data"]
    await _set_coach_module_status(transactional_session_factory, coach, ModuleAccessStatus.REVOKED)

    preview = await _preview(async_client, trainee_token, created["token"])
    accepted = await _accept(async_client, trainee_token, created["token"])

    assert (preview.status_code, accepted.status_code) == (404, 404)
    assert accepted.json()["message"] == _INVALID
    await _set_coach_module_status(transactional_session_factory, coach, ModuleAccessStatus.ACTIVE)
    assert (await _accept(async_client, trainee_token, created["token"])).status_code == 200


async def test_relationship_given_coach_module_revoked_will_stay_visible_and_endable_for_both_sides(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    coach, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    relationship_id = await _bind(async_client, coach_token, trainee_token)
    await _set_coach_module_status(transactional_session_factory, coach, ModuleAccessStatus.REVOKED)

    trainee_view = await async_client.get(
        f"{_URL}/relationships/{relationship_id}", headers=auth_headers(trainee_token)
    )
    ended = await async_client.post(f"{_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))

    assert trainee_view.json()["data"]["is_active"] is True
    assert ended.status_code == 200
    assert ended.json()["data"]["ended_at"] is not None


async def test_end_relationship_given_two_coaches_will_only_end_own_relationship_and_be_idempotent(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_a_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, coach_b_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    _, stranger_token = await _login(async_client, api_user_factory)
    rel_a = await _bind(async_client, coach_a_token, trainee_token)
    rel_b = await _bind(async_client, coach_b_token, trainee_token)
    end_url = f"{_URL}/relationships/{rel_a}/end"

    stranger_get = await async_client.get(f"{_URL}/relationships/{rel_a}", headers=auth_headers(stranger_token))
    stranger_end = await async_client.post(end_url, headers=auth_headers(stranger_token))
    first_end = await async_client.post(end_url, headers=auth_headers(coach_a_token))
    second_end = await async_client.post(end_url, headers=auth_headers(trainee_token))

    assert (stranger_get.status_code, stranger_end.status_code) == (404, 404)
    assert first_end.json()["data"]["ended_at"] == second_end.json()["data"]["ended_at"]
    active = await _list_relationships(async_client, trainee_token, "state=active")
    ended = await _list_relationships(async_client, trainee_token, "state=ended")
    assert [item["id"] for item in active] == [rel_b]
    assert [item["id"] for item in ended] == [rel_a]


async def test_accept_invitation_given_ended_relationship_will_not_revive_but_new_invitation_rebinds(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    old_token = (await _create_invitation(async_client, coach_token)).json()["data"]["token"]
    old_id = (await _accept(async_client, trainee_token, old_token)).json()["data"]["id"]
    await async_client.post(f"{_URL}/relationships/{old_id}/end", headers=auth_headers(trainee_token))

    replay = await _accept(async_client, trainee_token, old_token)
    new_id = await _bind(async_client, coach_token, trainee_token)

    assert replay.json()["data"]["is_active"] is False
    assert new_id != old_id
    async with transactional_session_factory() as session:
        active_count = len(
            (await session.scalars(select(CoachingRelationship).where(CoachingRelationship.ended_at.is_(None)))).all()
        )
    assert active_count == 1


async def test_two_users_given_mutual_coaching_will_hold_two_directed_relationships(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, token_a = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, token_b = await _login(async_client, api_user_factory, modules=_COACH_MODULES)

    await _bind(async_client, token_a, token_b)
    await _bind(async_client, token_b, token_a)

    roles = sorted(item["my_role"] for item in await _list_relationships(async_client, token_a, ""))
    assert roles == ["coach", "trainee"]


async def test_revoke_invitation_given_owner_other_user_and_accepted_will_follow_rules(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, other_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    pending = (await _create_invitation(async_client, coach_token)).json()["data"]
    used = (await _create_invitation(async_client, coach_token)).json()["data"]
    await _accept(async_client, trainee_token, used["token"])

    by_other = await _revoke(async_client, other_token, pending["id"])
    first = await _revoke(async_client, coach_token, pending["id"])
    again = await _revoke(async_client, coach_token, pending["id"])
    accepted = await _revoke(async_client, coach_token, used["id"])

    assert by_other.status_code == 404
    assert (first.json()["data"]["status"], again.json()["data"]["status"]) == ("revoked", "revoked")
    assert first.json()["data"]["revoked_at"] == again.json()["data"]["revoked_at"]
    assert accepted.status_code == 409


async def test_preview_and_accept_given_module_in_maintenance_will_return_unavailable_but_end_still_works(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    _, coach_token = await _login(async_client, api_user_factory, modules=_COACH_MODULES)
    _, trainee_token = await _login(async_client, api_user_factory)
    _, other_trainee_token = await _login(async_client, api_user_factory)
    relationship_id = await _bind(async_client, coach_token, trainee_token)
    token = (await _create_invitation(async_client, coach_token)).json()["data"]["token"]
    async with redis_manager.get_client() as redis:
        await redis.sadd(DISABLED_MODULES_KEY, ModuleCode.FITNESS_COACHING.value)

    preview = await _preview(async_client, other_trainee_token, token)
    accepted = await _accept(async_client, other_trainee_token, token)
    ended = await async_client.post(f"{_URL}/relationships/{relationship_id}/end", headers=auth_headers(trainee_token))

    assert (preview.status_code, accepted.status_code) == (503, 503)
    assert preview.json()["code"] == "MODULE_UNAVAILABLE"
    assert ended.status_code == 200


async def test_endpoints_given_no_login_will_return_unauthorized(async_client: AsyncClient) -> None:
    async_client.cookies.clear()

    responses = [
        await async_client.get(f"{_URL}/relationships"),
        await async_client.get(f"{_URL}/invitations"),
        await async_client.post(f"{_URL}/invitations/accept", json={"token": "x" * 43, "consent_version": 1}),
    ]

    assert [response.status_code for response in responses] == [401, 401, 401]


# ── helpers ──────────────────────────────────────────────────────────────────


async def _preview(client: AsyncClient, token: str, invitation_token: str) -> Response:
    return await client.post(
        f"{_URL}/invitations/preview", headers=auth_headers(token), json={"token": invitation_token}
    )


async def _revoke(client: AsyncClient, token: str, invitation_id: int) -> Response:
    return await client.post(f"{_URL}/invitations/{invitation_id}/revoke", headers=auth_headers(token))


async def _list_relationships(client: AsyncClient, token: str, query: str) -> list[dict[str, Any]]:
    response = await client.get(f"{_URL}/relationships?{query}", headers=auth_headers(token))
    assert response.status_code == 200
    return cast(list[dict[str, Any]], response.json()["data"]["items"])


async def _expire_invitation(factory: AsyncSessionFactory, invitation_id: int) -> None:
    """讓邀請到期；created_at 一併提前，維持 expires_at > created_at 的 CHECK。"""
    now = now_utc()
    async with factory() as session:
        await session.execute(
            update(CoachingInvitation)
            .where(CoachingInvitation.id == invitation_id)
            .values(created_at=now - timedelta(days=8), expires_at=now - timedelta(days=1))
        )
        await session.commit()


async def _set_coach_module_status(
    factory: AsyncSessionFactory,
    coach: ApiUserCredentials,
    status: ModuleAccessStatus,
) -> None:
    async with factory() as session:
        module_id = await session.scalar(
            select(SystemModule.id).where(SystemModule.code == ModuleCode.FITNESS_COACHING.value)
        )
        await session.execute(
            update(UserModuleAccess)
            .where(UserModuleAccess.user_id == coach.user_id, UserModuleAccess.module_id == module_id)
            .values(status=status)
        )
        await session.commit()
