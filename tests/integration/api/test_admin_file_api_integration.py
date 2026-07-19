from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory

_ADMIN_FILES = f"{settings.API_V1_STR}/admin/files"
_UPLOAD = f"{settings.API_V1_STR}/files/upload"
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


async def test_admin_files_given_regular_user_will_reject_every_admin_operation(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    headers = auth_headers(await async_login(async_client, credentials))

    responses = [
        await async_client.get(f"{_ADMIN_FILES}/", headers=headers),
        await async_client.delete(f"{_ADMIN_FILES}/purge-orphans", headers=headers),
        await async_client.delete(f"{_ADMIN_FILES}/999999", headers=headers),
    ]

    assert [response.status_code for response in responses] == [403, 403, 403]
    assert all(response.json()["code"] == "AUTH_ACCESS_DENIED" for response in responses)


async def test_admin_purge_given_orphans_from_multiple_users_will_delete_all_users_files(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    first = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    second = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    first_file = await _upload_png(async_client, auth_headers(await async_login(async_client, first)))
    second_file = await _upload_png(async_client, auth_headers(await async_login(async_client, second)))

    response = await async_client.delete(
        f"{_ADMIN_FILES}/purge-orphans",
        headers=await _admin_headers(async_client),
    )

    assert response.status_code == 200
    assert _success_data(response) == {"deleted_count": 2}
    assert not any(upload_dir.iterdir())
    for file_data in (first_file, second_file):
        served = await async_client.get(cast(str, file_data["url"]))
        assert served.status_code == 404


async def test_admin_delete_given_bound_file_will_return_documented_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    modules = frozenset({ModuleCode.FILES, ModuleCode.NOTE})
    owner = await api_user_factory.create(module_codes=modules)
    owner_headers = auth_headers(await async_login(async_client, owner))
    file_data = await _upload_png(async_client, owner_headers)
    note_response = await async_client.post(
        f"{settings.API_V1_STR}/notes/",
        headers=owner_headers,
        json={"title": "綁定測試", "content": f"![圖]({file_data['url']})", "visibility": "private"},
    )
    assert note_response.status_code == 200

    response = await async_client.delete(
        f"{_ADMIN_FILES}/{file_data['id']}",
        headers=await _admin_headers(async_client),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"
    assert response.json()["message"] == "此檔案仍被使用中，請先從內容中移除後再刪除"
    assert len(list(upload_dir.iterdir())) == 1
    assert (await async_client.get(cast(str, file_data["url"]))).status_code == 200


async def test_admin_files_openapi_given_global_scope_will_document_scope_and_responses(
    async_client: AsyncClient,
) -> None:
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    schema = cast(dict[str, object], response.json())
    delete = _operation(schema, f"{_ADMIN_FILES}/{{file_id}}", "delete")
    purge = _operation(schema, f"{_ADMIN_FILES}/purge-orphans", "delete")

    assert "不限上傳者" in cast(str, delete["description"])
    assert "系統內所有 User" in cast(str, purge["description"])
    assert {"401", "403", "404", "422"}.issubset(cast(dict[str, object], delete["responses"]))
    assert {"401", "403"}.issubset(cast(dict[str, object], purge["responses"]))


async def _upload_png(client: AsyncClient, headers: dict[str, str]) -> dict[str, object]:
    response = await client.post(
        _UPLOAD,
        headers=headers,
        files={"file": ("admin-file-test.png", _MINIMAL_PNG, "image/png")},
    )
    assert response.status_code == 200
    return _success_data(response)


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    client.cookies.clear()
    return auth_headers(token)


def _success_data(response: Response) -> dict[str, object]:
    body = cast(dict[str, object], response.json())
    assert body["result"] is True
    return cast(dict[str, object], body["data"])


def _operation(schema: dict[str, object], path: str, method: str) -> dict[str, object]:
    paths = cast(dict[str, object], schema["paths"])
    path_item = cast(dict[str, object], paths[path])
    return cast(dict[str, object], path_item[method])
