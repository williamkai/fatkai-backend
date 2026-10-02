from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode, NoteVisibility
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory, NoteFactory

_NOTES_BASE = "/v1/notes"
_GUIDES = "/v1/notes/public/guides"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_list_guide_notes_given_no_guide_will_return_empty_list(async_client: AsyncClient) -> None:
    response = await async_client.get(_GUIDES, params={"type": "DIET_LOG"})

    assert _success_list(response) == []


async def test_list_guide_notes_given_lowercase_type_will_return_422(async_client: AsyncClient) -> None:
    response = await async_client.get(_GUIDES, params={"type": "diet_log"})

    assert response.status_code == 422


async def test_list_guide_notes_given_unknown_type_will_return_422(async_client: AsyncClient) -> None:
    response = await async_client.get(_GUIDES, params={"type": "not-a-guide"})

    assert response.status_code == 422


async def test_list_guide_notes_given_missing_type_will_return_422(async_client: AsyncClient) -> None:
    response = await async_client.get(_GUIDES)

    assert response.status_code == 422


async def test_list_guide_notes_given_admin_public_note_will_return_full_content_anonymously(
    async_client: AsyncClient,
) -> None:
    admin_headers = await _admin_headers(async_client)
    created = await _create_note(async_client, admin_headers, title="飲食導覽", tags=["guide:DIET_LOG"])

    items = _success_list(await async_client.get(_GUIDES, params={"type": "DIET_LOG"}))

    assert [item["id"] for item in items] == [created]
    assert items[0]["title"] == "飲食導覽"
    assert items[0]["content"] == "導覽內文"
    assert set(items[0]) == {"id", "title", "content", "tags", "author_nickname", "created_at", "updated_at", "images"}


async def test_list_guide_notes_given_other_type_tag_will_not_leak_across_types(
    async_client: AsyncClient,
) -> None:
    admin_headers = await _admin_headers(async_client)
    await _create_note(async_client, admin_headers, title="訓練導覽", tags=["guide:WORKOUT_LOG"])

    items = _success_list(await async_client.get(_GUIDES, params={"type": "DIET_LOG"}))

    assert items == []


async def test_list_guide_notes_given_non_admin_author_with_same_tag_will_exclude_note(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    impostor = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    await note_factory.create(
        user_id=impostor.user_id,
        title="冒充導覽",
        content="一般使用者的公開筆記",
        tags=["guide:DIET_LOG"],
        visibility=NoteVisibility.PUBLIC,
    )

    items = _success_list(await async_client.get(_GUIDES, params={"type": "DIET_LOG"}))

    assert items == []


async def test_list_guide_notes_given_admin_private_note_will_exclude_note(async_client: AsyncClient) -> None:
    admin_headers = await _admin_headers(async_client)
    await _create_note(async_client, admin_headers, title="草稿", tags=["guide:DIET_LOG"], visibility="private")

    items = _success_list(await async_client.get(_GUIDES, params={"type": "DIET_LOG"}))

    assert items == []


async def test_list_guide_notes_given_multiple_notes_will_order_by_created_at_ascending(
    async_client: AsyncClient,
) -> None:
    admin_headers = await _admin_headers(async_client)
    first = await _create_note(async_client, admin_headers, title="第一篇", tags=["guide:WEIGHT_ENERGY_ANALYSIS"])
    second = await _create_note(async_client, admin_headers, title="第二篇", tags=["guide:WEIGHT_ENERGY_ANALYSIS"])

    items = _success_list(await async_client.get(_GUIDES, params={"type": "WEIGHT_ENERGY_ANALYSIS"}))

    assert [item["id"] for item in items] == [first, second]


async def test_list_guide_notes_given_regular_user_login_will_still_work_without_credentials(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    await async_login(async_client, credentials)
    async_client.cookies.clear()

    response = await async_client.get(_GUIDES, params={"type": "DIET_LOG"})

    assert _success_list(response) == []


async def _create_note(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    title: str,
    tags: list[str],
    visibility: str = "public",
) -> int:
    response = await client.post(
        f"{_NOTES_BASE}/",
        headers=headers,
        json={"title": title, "content": "導覽內文", "tags": tags, "visibility": visibility},
    )
    assert response.status_code == 200
    client.cookies.clear()
    return int(response.json()["data"]["id"])


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    """登入後立即清除 Cookie jar，改以顯式 Header 帶入，讓共用 client 維持匿名狀態。"""
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return auth_headers(token)


def _success_list(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    assert isinstance(body["data"], list)
    return body["data"]
