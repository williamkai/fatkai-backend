from __future__ import annotations

from datetime import datetime
from time import perf_counter
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode, NoteVisibility
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, NoteFactory

_BASE = "/v1/notes/public"
_PRIVATE_BASE = "/v1/notes"
_AUTHOR_NICKNAME = "公開作者"
_PUBLIC_CONTENT = "給訪客看的內容"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_list_public_notes_given_public_and_private_notes_will_return_only_public_summaries(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    public_id, private_id = await _create_public_note_scenario(api_user_factory, note_factory)
    _assert_client_is_anonymous(async_client)

    data = _success_data(await async_client.get(_BASE + "/"))

    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert set(item) == {
        "id",
        "title",
        "tags",
        "visibility",
        "content_preview",
        "cover_image_url",
        "author_nickname",
        "created_at",
        "updated_at",
    }
    assert {key: item[key] for key in set(item) - {"created_at", "updated_at"}} == {
        "id": public_id,
        "title": "公開測試文",
        "tags": ["public"],
        "visibility": "public",
        "content_preview": _PUBLIC_CONTENT,
        "cover_image_url": None,
        "author_nickname": _AUTHOR_NICKNAME,
    }
    _assert_api_datetime(item["created_at"])
    _assert_api_datetime(item["updated_at"])
    assert private_id not in {note["id"] for note in data["items"]}


async def test_get_public_note_given_public_and_private_notes_will_return_public_and_hide_private(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    public_id, private_id = await _create_public_note_scenario(api_user_factory, note_factory)
    _assert_client_is_anonymous(async_client)

    data = _success_data(await async_client.get(f"{_BASE}/{public_id}"))
    assert set(data) == {
        "id",
        "title",
        "content",
        "tags",
        "author_nickname",
        "created_at",
        "updated_at",
        "images",
    }
    assert {key: data[key] for key in set(data) - {"created_at", "updated_at"}} == {
        "id": public_id,
        "title": "公開測試文",
        "content": _PUBLIC_CONTENT,
        "tags": ["public"],
        "author_nickname": _AUTHOR_NICKNAME,
        "images": [],
    }
    _assert_api_datetime(data["created_at"])
    _assert_api_datetime(data["updated_at"])

    private_response = await async_client.get(f"{_BASE}/{private_id}")
    missing_response = await async_client.get(f"{_BASE}/2147483647")
    assert private_response.status_code == 404
    assert missing_response.status_code == 404
    assert (
        private_response.json()
        == missing_response.json()
        == {
            "result": False,
            "code": "RES_NOT_FOUND",
            "message": "找不到該筆記",
            "data": None,
        }
    )


async def test_public_read_given_authenticated_api_writes_will_expose_only_public_note(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    author = await api_user_factory.create(
        module_codes=frozenset({ModuleCode.NOTE}),
        nickname=_AUTHOR_NICKNAME,
    )
    headers = auth_headers(await async_login(async_client, author))
    public = await _create_note_via_api(
        async_client,
        headers,
        title="API 公開文",
        visibility=NoteVisibility.PUBLIC,
    )
    private = await _create_note_via_api(
        async_client,
        headers,
        title="API 私人文",
        visibility=NoteVisibility.PRIVATE,
    )
    _assert_client_is_anonymous(async_client)

    items = _success_data(await async_client.get(_BASE + "/"))["items"]
    public_detail = _success_data(await async_client.get(f"{_BASE}/{public['id']}"))
    private_response = await async_client.get(f"{_BASE}/{private['id']}")

    assert public["visibility"] == "public"
    assert private["visibility"] == "private"
    assert public["id"] in {item["id"] for item in items}
    assert private["id"] not in {item["id"] for item in items}
    assert public_detail["title"] == "API 公開文"
    assert private_response.status_code == 404


async def test_public_list_given_unclosed_image_markers_will_return_within_budget(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    author = await api_user_factory.create(nickname=_AUTHOR_NICKNAME)
    note_id = await note_factory.create(
        user_id=author.user_id,
        title="線性摘要測試",
        content="![" * 16_384,
        tags=[],
        visibility=NoteVisibility.PUBLIC,
    )
    _assert_client_is_anonymous(async_client)

    started = perf_counter()
    data = _success_data(await async_client.get(_BASE + "/"))
    elapsed = perf_counter() - started

    assert elapsed < 2.0
    assert data["items"][0]["id"] == note_id
    assert len(data["items"][0]["content_preview"]) == 80


async def test_public_list_given_oversized_keyword_will_return_422(async_client: AsyncClient) -> None:
    response = await async_client.get(_BASE + "/", params={"keyword": "x" * 201})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_public_note_openapi_will_document_shared_rate_limit(async_client: AsyncClient) -> None:
    schema = (await async_client.get("/openapi.json")).json()

    assert "429" in schema["paths"][_BASE + "/"]["get"]["responses"]
    assert "429" in schema["paths"][_BASE + "/{note_id}"]["get"]["responses"]


async def _create_note_via_api(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    title: str,
    visibility: NoteVisibility,
) -> dict[str, Any]:
    return _success_data(
        await client.post(
            _PRIVATE_BASE + "/",
            headers=headers,
            json={"title": title, "content": f"{title}內容", "tags": ["api"], "visibility": visibility.value},
        )
    )


async def _create_public_note_scenario(
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> tuple[int, int]:
    author = await api_user_factory.create(nickname=_AUTHOR_NICKNAME)
    public_id = await note_factory.create(
        user_id=author.user_id,
        title="公開測試文",
        content=_PUBLIC_CONTENT,
        tags=["public"],
        visibility=NoteVisibility.PUBLIC,
    )
    private_id = await note_factory.create(
        user_id=author.user_id,
        title="私人測試文",
        content="不應被訪客讀到",
        tags=[],
        visibility=NoteVisibility.PRIVATE,
    )
    return public_id, private_id


def _assert_client_is_anonymous(client: AsyncClient) -> None:
    assert len(client.cookies) == 0
    assert client.headers.get("authorization") is None


def _assert_api_datetime(value: object) -> None:
    assert isinstance(value, str)
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() is not None


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    assert isinstance(body["data"], dict)
    return body["data"]
