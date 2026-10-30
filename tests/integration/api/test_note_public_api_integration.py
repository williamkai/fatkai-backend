from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import NoteVisibility
from tests.support.api_client import async_cookie_login, async_login, auth_headers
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
) -> None:
    """以 Admin 帳號透過一般筆記 API 寫入：Admin 申請 public 略過審核，直接生效。"""
    headers = await _admin_headers(async_client)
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


async def test_public_list_given_equal_updated_at_will_paginate_by_descending_id(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    author = await api_user_factory.create(nickname=_AUTHOR_NICKNAME)
    tied_at = datetime(2026, 7, 19, tzinfo=UTC)
    created_ids = [
        await note_factory.create(
            user_id=author.user_id,
            title=f"公開同時筆記{index}",
            content="固定公開內容",
            tags=[],
            visibility=NoteVisibility.PUBLIC,
            updated_at=tied_at,
        )
        for index in range(3)
    ]
    _assert_client_is_anonymous(async_client)

    page_ids = []
    for page in (1, 2, 3):
        response = await async_client.get(_BASE + "/", params={"page": page, "per_page": 1})
        page_ids.append(_success_data(response)["items"][0]["id"])

    assert page_ids == sorted(created_ids, reverse=True)
    assert len(set(page_ids)) == 3


async def test_public_note_openapi_given_public_routes_will_document_shared_rate_limit(
    async_client: AsyncClient,
) -> None:
    schema = (await async_client.get("/openapi.json")).json()

    assert "429" in schema["paths"][_BASE + "/"]["get"]["responses"]
    assert "429" in schema["paths"][_BASE + "/{note_id}"]["get"]["responses"]
    create_description = schema["paths"][_PRIVATE_BASE + "/"]["post"]["description"]
    assert "公開列表 API 尚未實作" not in create_description
    assert "GET /notes/public/" in create_description


async def test_public_list_given_slashless_or_slashed_path_will_remain_public(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    anonymous = [await async_client.get(_BASE), await async_client.get(_BASE + "/")]
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))
    authenticated = [
        await async_client.get(_BASE, headers=headers),
        await async_client.get(_BASE + "/", headers=headers),
    ]

    assert [response.status_code for response in anonymous + authenticated] == [200, 200, 200, 200]
    assert all(response.json()["code"] == "SUCCESS" for response in anonymous + authenticated)


async def test_list_public_notes_given_keyword_and_tag_will_match_documented_fields(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """keyword 只比對標題／內容、不比對標籤；tag 精確篩選；公開搜尋不接受 visibility 參數。"""
    author = await api_user_factory.create()
    tagged_id = await note_factory.create(
        user_id=author.user_id,
        title="一般標題",
        content="一般內容",
        tags=["獨特標籤甲"],
        visibility=NoteVisibility.PUBLIC,
    )

    by_keyword = _success_data(await async_client.get(_BASE + "/", params={"keyword": "獨特標籤甲"}))
    by_tag = _success_data(await async_client.get(_BASE + "/", params={"tag": "獨特標籤甲"}))
    schema = (await async_client.get("/openapi.json")).json()
    param_names = {param["name"] for param in schema["paths"][_BASE + "/"]["get"]["parameters"]}

    assert by_keyword["items"] == []
    assert [item["id"] for item in by_tag["items"]] == [tagged_id]
    assert "visibility" not in param_names and {"keyword", "tag"} <= param_names


async def test_list_public_notes_given_wildcard_keyword_will_match_literal_text_only(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """P3-3：keyword 內的 % 與 _ 是字面文字，不是 LIKE 萬用字元。"""
    author = await api_user_factory.create()
    literal_id = await note_factory.create(
        user_id=author.user_id,
        title="折扣 100%_特價",
        content="內容",
        tags=[],
        visibility=NoteVisibility.PUBLIC,
    )
    await note_factory.create(
        user_id=author.user_id,
        title="完全無關的標題",
        content="內容",
        tags=[],
        visibility=NoteVisibility.PUBLIC,
    )

    percent = _success_data(await async_client.get(_BASE + "/", params={"keyword": "%"}))
    underscore = _success_data(await async_client.get(_BASE + "/", params={"keyword": "_"}))
    both = _success_data(await async_client.get(_BASE + "/", params={"keyword": "100%_"}))

    assert [item["id"] for item in percent["items"]] == [literal_id]
    assert [item["id"] for item in underscore["items"]] == [literal_id]
    assert [item["id"] for item in both["items"]] == [literal_id]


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


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    """登入後立即清除 Cookie jar，改以顯式 Header 帶入，讓共用 client 維持匿名狀態。"""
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
    assert {key: body[key] for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    assert isinstance(body["data"], dict)
    return body["data"]
