from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_NOTES_BASE = "/v1/notes"
_PUBLIC_BASE = "/v1/notes/public"
_ADMIN_BASE = "/v1/admin/notes"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_list_pending_notes_given_regular_user_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(f"{_ADMIN_BASE}/pending", headers=headers)

    assert response.status_code == 403


async def test_get_pending_note_given_admin_will_return_full_content_and_hide_other_states(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """L-050：Admin 審核前可讀待審全文；一般 User 403；私人筆記對 Admin 仍回 404。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}), nickname="申請人")
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)
    long_content = "完整審核內容" * 40
    pending = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "待審全文", "content": long_content, "tags": ["審核"], "visibility": "public"},
        )
    )
    private = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "私人筆記", "content": "不給 Admin 看", "tags": [], "visibility": "private"},
        )
    )

    detail = _success_data(await async_client.get(f"{_ADMIN_BASE}/pending/{pending['id']}", headers=admin_headers))
    regular = await async_client.get(f"{_ADMIN_BASE}/pending/{pending['id']}", headers=owner_headers)
    private_read = await async_client.get(f"{_ADMIN_BASE}/pending/{private['id']}", headers=admin_headers)

    assert (detail["content"], detail["tags"], detail["user_id"]) == (long_content, ["審核"], credentials.user_id)
    assert detail["author_nickname"] == "申請人"
    assert regular.status_code == 403
    assert private_read.status_code == 404


async def test_admin_note_actions_given_regular_user_will_return_403_and_keep_pending_hidden(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-073：一般 User 不能核准／駁回／下架；待審筆記不出現在公開列表與公開詳情，狀態不變。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))
    pending = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=headers,
            json={"title": "待審隱藏", "content": "待審內容", "tags": [], "visibility": "public"},
        )
    )

    actions = [
        await async_client.patch(f"{_ADMIN_BASE}/{pending['id']}/{action}", headers=headers)
        for action in ("approve", "reject", "takedown")
    ]
    public_list = _success_data(await async_client.get(f"{_PUBLIC_BASE}/", params={"keyword": "待審隱藏"}))
    public_detail = await async_client.get(f"{_PUBLIC_BASE}/{pending['id']}")
    persisted = _success_data(await async_client.get(f"{_NOTES_BASE}/{pending['id']}", headers=headers))

    assert [response.status_code for response in actions] == [403, 403, 403]
    assert public_list["items"] == []
    assert public_detail.status_code == 404
    assert persisted["visibility"] == "pending"


async def test_note_review_lifecycle_given_admin_approves_will_expose_publicly(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """非 Admin 申請 public 先轉 pending；Admin 於審核佇列看到後核准，筆記才會出現在公開列表。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)

    created = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "申請公開", "content": "審核流程測試內容", "tags": [], "visibility": "public"},
        )
    )
    note_id = created["id"]
    assert created["visibility"] == "pending"

    pending_list = _success_data(await async_client.get(f"{_ADMIN_BASE}/pending", headers=admin_headers))
    assert note_id in {item["id"] for item in pending_list["items"]}
    pending_item = next(item for item in pending_list["items"] if item["id"] == note_id)
    assert pending_item["user_id"] == credentials.user_id

    approved = _success_data(await async_client.patch(f"{_ADMIN_BASE}/{note_id}/approve", headers=admin_headers))
    assert approved["visibility"] == "public"

    public_detail = await async_client.get(f"{_PUBLIC_BASE}/{note_id}")
    assert public_detail.status_code == 200


async def test_note_review_lifecycle_given_admin_rejects_will_stay_hidden_and_allow_resubmit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)

    created = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "被拒的申請", "content": "審核流程測試內容", "tags": [], "visibility": "public"},
        )
    )
    note_id = created["id"]

    rejected = _success_data(await async_client.patch(f"{_ADMIN_BASE}/{note_id}/reject", headers=admin_headers))
    assert rejected["visibility"] == "rejected"

    public_after_reject = await async_client.get(f"{_PUBLIC_BASE}/{note_id}")
    assert public_after_reject.status_code == 404

    resubmitted = _success_data(
        await async_client.patch(f"{_NOTES_BASE}/{note_id}", headers=owner_headers, json={"visibility": "public"})
    )
    assert resubmitted["visibility"] == "pending"


async def test_approve_note_given_not_pending_will_return_400(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)
    created = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "私人筆記", "content": "內容", "tags": [], "visibility": "private"},
        )
    )

    response = await async_client.patch(f"{_ADMIN_BASE}/{created['id']}/approve", headers=admin_headers)

    assert response.status_code == 400
    assert response.json()["code"] == "BIZ_RULE_VIOLATION"


async def test_reject_note_given_missing_will_return_404(
    async_client: AsyncClient,
) -> None:
    admin_headers = await _admin_headers(async_client)

    response = await async_client.patch(f"{_ADMIN_BASE}/2147483647/reject", headers=admin_headers)

    assert response.status_code == 404


async def test_list_public_notes_for_admin_given_regular_user_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.get(f"{_ADMIN_BASE}/public", headers=headers)

    assert response.status_code == 403


async def test_take_down_note_lifecycle_given_admin_will_hide_and_require_review_on_resubmit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Admin 在公開筆記列表看到違規內容後直接下架；下架後不可見，作者重新申請公開需再走審核。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)

    created = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "違規內容", "content": "審核流程測試內容", "tags": [], "visibility": "public"},
        )
    )
    note_id = created["id"]
    approved = _success_data(await async_client.patch(f"{_ADMIN_BASE}/{note_id}/approve", headers=admin_headers))
    assert approved["visibility"] == "public"

    public_list = _success_data(await async_client.get(f"{_ADMIN_BASE}/public", headers=admin_headers))
    assert note_id in {item["id"] for item in public_list["items"]}
    listed_item = next(item for item in public_list["items"] if item["id"] == note_id)
    assert listed_item["user_id"] == credentials.user_id

    taken_down = _success_data(await async_client.patch(f"{_ADMIN_BASE}/{note_id}/takedown", headers=admin_headers))
    assert taken_down["visibility"] == "private"

    public_after_takedown = await async_client.get(f"{_PUBLIC_BASE}/{note_id}")
    assert public_after_takedown.status_code == 404

    resubmitted = _success_data(
        await async_client.patch(f"{_NOTES_BASE}/{note_id}", headers=owner_headers, json={"visibility": "public"})
    )
    assert resubmitted["visibility"] == "pending"


async def test_take_down_note_given_not_public_will_return_400(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_headers(async_client)
    created = _success_data(
        await async_client.post(
            f"{_NOTES_BASE}/",
            headers=owner_headers,
            json={"title": "私人筆記", "content": "內容", "tags": [], "visibility": "private"},
        )
    )

    response = await async_client.patch(f"{_ADMIN_BASE}/{created['id']}/takedown", headers=admin_headers)

    assert response.status_code == 400
    assert response.json()["code"] == "BIZ_RULE_VIOLATION"


async def test_take_down_note_given_missing_will_return_404(
    async_client: AsyncClient,
) -> None:
    admin_headers = await _admin_headers(async_client)

    response = await async_client.patch(f"{_ADMIN_BASE}/2147483647/takedown", headers=admin_headers)

    assert response.status_code == 404


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return auth_headers(token)


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert isinstance(body["data"], dict)
    return body["data"]
