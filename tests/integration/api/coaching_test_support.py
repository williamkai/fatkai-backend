"""Coaching API 整合測試共用 helper：建立並登入使用者、發邀請、接受邀請、綁定關係。"""

from __future__ import annotations

from typing import cast

from httpx import AsyncClient, Response

from app.features.coaching.constants import COACHING_CONSENT_VERSION
from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserCredentials, ApiUserFactory

COACHING_URL = "/v1/coaching"
COACH_MODULES = frozenset({ModuleCode.FITNESS_COACHING})


async def login_user(
    client: AsyncClient,
    factory: ApiUserFactory,
    *,
    nickname: str | None = None,
    modules: frozenset[ModuleCode] = frozenset(),
) -> tuple[ApiUserCredentials, str]:
    credentials = await factory.create(module_codes=modules, nickname=nickname)
    return credentials, await async_login(client, credentials)


async def create_invitation(client: AsyncClient, token: str) -> Response:
    return await client.post(f"{COACHING_URL}/invitations", headers=auth_headers(token))


async def accept_invitation(
    client: AsyncClient,
    token: str,
    invitation_token: str,
    *,
    consent_version: int = COACHING_CONSENT_VERSION,
) -> Response:
    return await client.post(
        f"{COACHING_URL}/invitations/accept",
        headers=auth_headers(token),
        json={"token": invitation_token, "consent_version": consent_version},
    )


async def bind_relationship(client: AsyncClient, coach_token: str, trainee_token: str) -> int:
    """教練發邀請、學員接受，回傳新關係 id。"""
    invitation_token = (await create_invitation(client, coach_token)).json()["data"]["token"]
    accepted = await accept_invitation(client, trainee_token, invitation_token)
    assert accepted.status_code == 200
    return cast(int, accepted.json()["data"]["id"])


async def create_public_exercise(client: AsyncClient, token: str, name: str, part: str = "胸") -> tuple[int, int]:
    """建立動作；回傳 (Public Exercise id, 建立者私人 Fork id)。課表只能引用前者。"""
    response = await client.post("/v1/exercises/", headers=auth_headers(token), json={"name": name, "part": part})
    assert response.status_code == 200
    fork = response.json()["data"]
    assert fork["is_public"] is False and fork["parent_id"] is not None
    return cast(int, fork["parent_id"]), cast(int, fork["id"])
