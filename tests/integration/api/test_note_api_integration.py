from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_BASE = "/v1/notes"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_notes_given_user_without_note_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await async_client.get(_BASE + "/", headers=auth_headers(token))

    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 NOTE 模組的權限",
        "data": None,
    }


async def test_note_lifecycle_given_user_with_note_module_will_create_update_and_delete_note(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    await _assert_note_list_is_empty(async_client, headers)
    created = await _create_note(async_client, headers)
    note_id = created["id"]
    await _assert_note_is_listed(async_client, headers, note_id)
    await _assert_note_detail(async_client, headers, note_id)
    await _update_note(async_client, headers, note_id)
    await _assert_updated_note_detail(async_client, headers, note_id)
    await _delete_note(async_client, headers, note_id)
    await _assert_note_is_missing(async_client, headers, note_id)
    await _assert_note_list_is_empty(async_client, headers)


async def _assert_note_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data["total"] == 0
    assert data["items"] == []


async def _create_note(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "title": "測試筆記",
            "content": "這是一篇測試筆記內容",
            "tags": ["test"],
            "visibility": "private",
        },
    )
    data = _success_data(response)
    assert isinstance(data["id"], int) and data["id"] > 0
    assert {key: data[key] for key in ("title", "content", "tags", "visibility", "images")} == {
        "title": "測試筆記",
        "content": "這是一篇測試筆記內容",
        "tags": ["test"],
        "visibility": "private",
        "images": [],
    }
    assert "client_uuid" not in data
    return data


async def _assert_note_is_listed(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert {key: data[key] for key in ("total", "page", "per_page", "total_pages")} == {
        "total": 1,
        "page": 1,
        "per_page": 20,
        "total_pages": 1,
    }
    item = data["items"][0]
    assert item["id"] == note_id
    assert item["content_preview"] == "這是一篇測試筆記內容"
    assert item["cover_image_url"] is None
    assert "content" not in item and "images" not in item


async def _assert_note_detail(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    data = _success_data(await client.get(f"{_BASE}/{note_id}", headers=headers))
    assert {key: data[key] for key in ("id", "title", "content", "tags", "visibility", "images")} == {
        "id": note_id,
        "title": "測試筆記",
        "content": "這是一篇測試筆記內容",
        "tags": ["test"],
        "visibility": "private",
        "images": [],
    }


async def _update_note(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    response = await client.patch(
        f"{_BASE}/{note_id}",
        headers=headers,
        json={"title": "更新筆記標題", "visibility": "public"},
    )
    data = _success_data(response)
    assert data["id"] == note_id
    assert data["title"] == "更新筆記標題"
    assert data["visibility"] == "public"
    assert data["content"] == "這是一篇測試筆記內容"
    assert data["tags"] == ["test"]


async def _assert_updated_note_detail(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    data = _success_data(await client.get(f"{_BASE}/{note_id}", headers=headers))
    assert {key: data[key] for key in ("id", "title", "content", "tags", "visibility", "images")} == {
        "id": note_id,
        "title": "更新筆記標題",
        "content": "這是一篇測試筆記內容",
        "tags": ["test"],
        "visibility": "public",
        "images": [],
    }


async def _delete_note(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    response = await client.delete(f"{_BASE}/{note_id}", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"result": True, "code": "SUCCESS", "message": "Success", "data": True}


async def _assert_note_is_missing(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    response = await client.get(f"{_BASE}/{note_id}", headers=headers)
    assert response.status_code == 404
    assert response.json() == {
        "result": False,
        "code": "RES_NOT_FOUND",
        "message": "找不到該筆記",
        "data": None,
    }


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]
