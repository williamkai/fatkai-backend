from __future__ import annotations

import re
from pathlib import Path
from typing import cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from app.core.config import settings
from app.features.file.constants import ORIGINAL_FILENAME_MAX_LENGTH
from app.features.file.models import FileResource
from app.features.file.services.file_service import MAX_IMAGE_SIZE
from app.shared.constants import FilePurpose, ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

_UPLOAD_URL = "/v1/files/upload"
_PUBLIC_FILE_PREFIX = "/v1/files/public/"

# 最小合法 PNG（1x1 透明像素）。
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


@pytest.mark.parametrize("case", ("oversized", "mime_mismatch"))
async def test_upload_given_invalid_http_file_will_return_business_error_without_residue(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
    case: str,
) -> None:
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    headers = auth_headers(await async_login(async_client, user))
    content = _MINIMAL_PNG + b"x" * MAX_IMAGE_SIZE if case == "oversized" else _MINIMAL_PNG
    mime = "image/jpeg" if case == "mime_mismatch" else "image/png"
    filename = "image.jpg" if case == "mime_mismatch" else "image.png"

    response = await async_client.post(_UPLOAD_URL, headers=headers, files={"file": (filename, content, mime)})

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "BIZ_RULE_VIOLATION"
    assert response.json()["result"] is False
    assert response.json()["data"] is None
    assert list(upload_dir.iterdir()) == []
    async with transactional_session_factory() as session:
        count = await session.scalar(select(func.count(FileResource.id)).where(FileResource.user_id == user.user_id))
    assert count == 0


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """將每個案例的上傳目錄隔離至 pytest 暫存目錄。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


async def test_file_upload_given_user_without_files_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)

    response = await _upload_png(async_client, token)

    _assert_files_access_denied(response)
    assert not any(upload_dir.iterdir())


async def test_file_upload_given_user_with_files_module_will_persist_and_serve_png(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    token = await async_login(async_client, credentials)

    response = await _upload_png(async_client, token)

    file_id, file_url = await _assert_successful_upload(async_client, response, upload_dir)
    await _assert_file_record(
        transactional_session_factory,
        file_id=file_id,
        file_url=file_url,
        user_id=credentials.user_id,
    )


async def test_file_upload_given_user_with_only_note_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    token = await async_login(async_client, credentials)

    response = await _upload_png(async_client, token)

    _assert_files_access_denied(response)
    assert not any(upload_dir.iterdir())


async def test_file_upload_given_filename_boundary_will_accept_255_and_reject_256_without_residue(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    token = await async_login(async_client, credentials)
    valid_name = "a" * (ORIGINAL_FILENAME_MAX_LENGTH - 4) + ".png"

    valid_response = await _upload_png(async_client, token, filename=valid_name)
    assert valid_response.status_code == 200
    assert valid_response.json()["data"]["filename"] == valid_name
    stored_files = set(upload_dir.iterdir())

    invalid_response = await _upload_png(async_client, token, filename="a" * (ORIGINAL_FILENAME_MAX_LENGTH + 1))
    assert invalid_response.status_code == 400
    assert invalid_response.json()["message"] == "檔案名稱不可超過255字元"
    assert set(upload_dir.iterdir()) == stored_files


async def test_file_upload_given_too_many_requests_will_return_429_without_extra_file(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """B-1：超過 file_upload 限流後回 429，被拒絕的請求不得落檔。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    token = await async_login(async_client, credentials)
    limit = settings.RATE_LIMIT.file_upload_times

    responses = [await _upload_png(async_client, token) for _ in range(limit + 1)]

    assert [response.status_code for response in responses[:limit]] == [200] * limit
    assert responses[-1].status_code == 429
    assert responses[-1].json()["code"] == "RATE_LIMIT_EXCEEDED"
    assert len(list(upload_dir.iterdir())) == limit


async def _upload_png(client: AsyncClient, token: str, *, filename: str = "test.png") -> Response:
    return await client.post(
        _UPLOAD_URL,
        headers=auth_headers(token),
        files={"file": (filename, _MINIMAL_PNG, "image/png")},
    )


def _assert_files_access_denied(response: Response) -> None:
    assert response.status_code == 403
    assert response.json() == {
        "result": False,
        "code": "AUTH_ACCESS_DENIED",
        "message": "您沒有 FILES 模組的權限",
        "data": None,
    }


async def _assert_successful_upload(
    client: AsyncClient,
    response: Response,
    upload_dir: Path,
) -> tuple[int, str]:
    assert response.status_code == 200
    body = cast(dict[str, object], response.json())
    assert set(body) == {"result", "code", "message", "data"}
    assert {key: body[key] for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    data = cast(dict[str, object], body["data"])
    assert set(data) == {"id", "url", "filename"}
    assert isinstance(data["id"], int) and data["id"] > 0
    assert data["filename"] == "test.png"
    url = data["url"]
    assert isinstance(url, str)
    assert re.fullmatch(r"/v1/files/public/[0-9a-f]{32}\.png", url)
    stored_path = upload_dir / url.removeprefix(_PUBLIC_FILE_PREFIX)
    assert stored_path.read_bytes() == _MINIMAL_PNG
    served = await client.get(url)
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert served.content == _MINIMAL_PNG
    return data["id"], url


async def _assert_file_record(
    session_factory: AsyncSessionFactory,
    *,
    file_id: int,
    file_url: str,
    user_id: int,
) -> None:
    async with session_factory() as session:
        record = await session.get(FileResource, file_id)

    assert record is not None
    assert (record.user_id, record.url, record.filename, record.file_type, record.purpose) == (
        user_id,
        file_url,
        "test.png",
        "image/png",
        FilePurpose.ATTACHMENT,
    )


async def test_file_upload_openapi_given_success_response_will_declare_non_null_filename(
    async_client: AsyncClient,
) -> None:
    """成功上傳的 filename 一定是非空字串，OpenAPI 不應宣告 null（L-024）。"""
    schema = (await async_client.get("/openapi.json")).json()

    filename = schema["components"]["schemas"]["FileUploadResponse"]["properties"]["filename"]

    assert filename["type"] == "string"
    assert "anyOf" not in filename


async def test_file_upload_given_storage_unavailable_will_return_503_without_record(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """R-024：上傳目錄無法建立時，route 回 503 統一錯誤 envelope，且不寫入 FileResource。"""
    blocked = tmp_path / "not-a-directory"
    blocked.write_bytes(b"")  # 同名檔案讓 mkdir 失敗（FileExistsError 屬 OSError）
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", blocked)
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    token = await async_login(async_client, credentials)

    response = await _upload_png(async_client, token)

    assert response.status_code == 503
    assert response.json() == {
        "result": False,
        "code": "SYS_FILE_STORAGE_UNAVAILABLE",
        "message": "檔案儲存服務暫時無法使用，請稍後再試",
        "data": None,
    }
    async with transactional_session_factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(FileResource).where(FileResource.user_id == credentials.user_id)
        )
    assert count == 0
