from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.features.note.repositories import NoteFileAttachmentRepository
from app.shared.constants import ModuleCode, NoteVisibility
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory, NoteFactory

_BASE = "/v1/notes"
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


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


async def test_private_note_given_admin_uses_regular_routes_will_preserve_owner_boundary(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    owner_headers = auth_headers(await async_login(async_client, credentials))
    note_id = _success_data(await _create_note_response(async_client, owner_headers))["id"]
    admin_headers = await _admin_headers(async_client)

    read = await async_client.get(f"{_BASE}/{note_id}", headers=admin_headers)
    publish = await async_client.patch(
        f"{_BASE}/{note_id}",
        headers=admin_headers,
        json={"title": "管理員改寫", "visibility": "public"},
    )
    delete = await async_client.delete(f"{_BASE}/{note_id}", headers=admin_headers)

    assert [read.status_code, publish.status_code, delete.status_code] == [403, 403, 403]
    persisted = _success_data(await async_client.get(f"{_BASE}/{note_id}", headers=owner_headers))
    assert (persisted["title"], persisted["visibility"]) == ("測試筆記", "private")
    public = await async_client.get(f"{_BASE}/public/{note_id}")
    assert public.status_code == 404


async def test_update_note_given_null_fields_will_reject_required_without_changing_attachment(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE, ModuleCode.FILES}))
    headers = auth_headers(await async_login(async_client, credentials))
    upload = await async_client.post(
        "/v1/files/upload",
        headers=headers,
        files={"file": ("note.png", _MINIMAL_PNG, "image/png")},
    )
    image_url = _success_data(upload)["url"]
    created = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={
                "title": "不可清空筆記",
                "content": f"![附件]({image_url})",
                "tags": ["保留"],
                "visibility": "private",
            },
        )
    )

    for field_name in ("title", "content", "visibility"):
        response = await async_client.patch(f"{_BASE}/{created['id']}", headers=headers, json={field_name: None})
        assert response.status_code == 422
        assert response.json()["code"] == "VALIDATION_ERROR"

    persisted = _success_data(await async_client.get(f"{_BASE}/{created['id']}", headers=headers))
    assert (persisted["title"], persisted["content"], persisted["visibility"]) == (
        "不可清空筆記",
        f"![附件]({image_url})",
        "private",
    )
    assert persisted["images"] == [{"url": image_url, "filename": "note.png", "file_type": "image/png"}]
    cleared = _success_data(await async_client.patch(f"{_BASE}/{created['id']}", headers=headers, json={"tags": None}))
    assert cleared["tags"] is None and cleared["images"] == persisted["images"]
    assert any(upload_dir.iterdir())


async def test_search_notes_given_equal_updated_at_will_paginate_by_descending_id(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))
    tied_at = datetime(2026, 7, 19, tzinfo=UTC)
    created_ids = [
        await note_factory.create(
            user_id=credentials.user_id,
            title=f"同時筆記{index}",
            content="固定內容",
            tags=[],
            visibility=NoteVisibility.PRIVATE,
            updated_at=tied_at,
        )
        for index in range(3)
    ]

    page_ids = []
    for page in (1, 2, 3):
        response = await async_client.get(_BASE + "/", headers=headers, params={"page": page, "per_page": 1})
        page_ids.append(_success_data(response)["items"][0]["id"])

    assert page_ids == sorted(created_ids, reverse=True)
    assert len(set(page_ids)) == 3


async def test_note_write_given_attachment_urls_exceed_limit_will_return_422_without_changes(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))
    oversized_content = " ".join(f"/v1/files/public/image-{index}.png" for index in range(101))

    rejected_create = await async_client.post(
        _BASE + "/",
        headers=headers,
        json={"title": "附件超限", "content": oversized_content},
    )
    assert rejected_create.status_code == 422
    await _assert_note_list_is_empty(async_client, headers)

    created = await _create_note(async_client, headers)
    rejected_update = await async_client.patch(
        f"{_BASE}/{created['id']}",
        headers=headers,
        json={"title": "不應寫入", "content": oversized_content},
    )
    assert rejected_update.status_code == 422
    persisted = _success_data(await async_client.get(f"{_BASE}/{created['id']}", headers=headers))
    assert (persisted["title"], persisted["content"]) == ("測試筆記", "這是一篇測試筆記內容")


async def _assert_note_list_is_empty(client: AsyncClient, headers: dict[str, str]) -> None:
    data = _success_data(await client.get(_BASE + "/", headers=headers))
    assert data["total"] == 0
    assert data["items"] == []


async def _create_note(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await _create_note_response(client, headers)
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


async def _create_note_response(client: AsyncClient, headers: dict[str, str]) -> Response:
    return await client.post(
        _BASE + "/",
        headers=headers,
        json={
            "title": "測試筆記",
            "content": "這是一篇測試筆記內容",
            "tags": ["test"],
            "visibility": "private",
        },
    )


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
    """一般使用者申請 public：不會直接生效，會先轉為 pending 等待 Admin 審核。"""
    response = await client.patch(
        f"{_BASE}/{note_id}",
        headers=headers,
        json={"title": "更新筆記標題", "visibility": "public"},
    )
    data = _success_data(response)
    assert data["id"] == note_id
    assert data["title"] == "更新筆記標題"
    assert data["visibility"] == "pending"
    assert data["content"] == "這是一篇測試筆記內容"
    assert data["tags"] == ["test"]


async def _assert_updated_note_detail(client: AsyncClient, headers: dict[str, str], note_id: int) -> None:
    data = _success_data(await client.get(f"{_BASE}/{note_id}", headers=headers))
    assert {key: data[key] for key in ("id", "title", "content", "tags", "visibility", "images")} == {
        "id": note_id,
        "title": "更新筆記標題",
        "content": "這是一篇測試筆記內容",
        "tags": ["test"],
        "visibility": "pending",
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


async def test_note_writes_given_user_without_note_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-073：NOTE router guard 套用到建立、修改與刪除。"""
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))
    payload = {"title": "x", "content": "x", "tags": [], "visibility": "private"}

    responses = [
        await async_client.post(_BASE + "/", headers=headers, json=payload),
        await async_client.patch(f"{_BASE}/1", headers=headers, json={"title": "y"}),
        await async_client.delete(f"{_BASE}/1", headers=headers),
    ]

    assert [response.status_code for response in responses] == [403, 403, 403]


async def test_note_writes_given_attachment_persist_failure_will_roll_back_note_and_attachments(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-074：Note 已 flush、附件寫入後失敗，create 不留下 Note；PATCH／DELETE 保留原內容與附件。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE, ModuleCode.FILES}))
    headers = auth_headers(await async_login(async_client, credentials))
    upload = await async_client.post(
        "/v1/files/upload", headers=headers, files={"file": ("a.png", _MINIMAL_PNG, "image/png")}
    )
    image_url = _success_data(upload)["url"]
    original = _success_data(
        await async_client.post(
            _BASE + "/",
            headers=headers,
            json={"title": "原筆記", "content": f"![圖]({image_url})", "tags": [], "visibility": "private"},
        )
    )
    original_save = NoteFileAttachmentRepository.save_changes

    async def failing_save(self: NoteFileAttachmentRepository, *args: Any, **kwargs: Any) -> None:
        await original_save(self, *args, **kwargs)
        raise DatabaseError(message="injected")

    monkeypatch.setattr(NoteFileAttachmentRepository, "save_changes", failing_save)
    created = await async_client.post(
        _BASE + "/", headers=headers, json={"title": "失敗", "content": f"![圖]({image_url})", "visibility": "private"}
    )
    patched = await async_client.patch(f"{_BASE}/{original['id']}", headers=headers, json={"content": "移除附件"})
    deleted = await async_client.delete(f"{_BASE}/{original['id']}", headers=headers)
    monkeypatch.undo()

    assert (created.status_code, patched.status_code, deleted.status_code) == (500, 500, 500)
    listed = _success_data(await async_client.get(_BASE + "/", headers=headers))["items"]
    assert [item["id"] for item in listed] == [original["id"]]
    persisted = _success_data(await async_client.get(f"{_BASE}/{original['id']}", headers=headers))
    assert persisted["content"] == f"![圖]({image_url})"
    assert [image["url"] for image in persisted["images"]] == [image_url]
    assert any(upload_dir.iterdir())


async def test_approved_public_note_given_content_only_patch_will_stay_public_with_new_content(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """R-075：known-design §50，已核准的公開筆記只改內容、不傳 visibility，仍為 public 且公開詳情顯示新內容。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    headers = auth_headers(await async_login(async_client, credentials))
    note_id = await note_factory.create(
        user_id=credentials.user_id, title="已核准", content="舊內容", tags=[], visibility=NoteVisibility.PUBLIC
    )

    patched = _success_data(await async_client.patch(f"{_BASE}/{note_id}", headers=headers, json={"content": "新內容"}))
    async_client.cookies.clear()
    public = _success_data(await async_client.get(f"{_BASE}/public/{note_id}"))

    assert patched["visibility"] == "public"
    assert public["content"] == "新內容"


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200
    body = response.json()
    assert body["result"] is True
    assert body["code"] == "SUCCESS"
    assert body["message"] == "Success"
    assert isinstance(body["data"], dict)
    return body["data"]


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)
