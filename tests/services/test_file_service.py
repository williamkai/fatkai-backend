# tests/services/test_file_service.py
"""FileService 單元測試（上傳以 tmp_path／mock 隔離；路徑安全與讀檔）。"""

import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BusinessError, DatabaseError, NotFoundError
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.shared.constants import UNBOUND_RESOURCE_ID, ResourceType

# 最小 JPEG 檔頭（通過 magic bytes sniff）
_MIN_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF"


def _svc(mock_db: AsyncMock) -> FileService:
    return FileService(mock_db, AsyncMock(spec=FileResourceRepository))


@pytest.mark.unit
def test_get_local_file_given_path_traversal_will_raise_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_local_file_path：含路徑分隔或跳脫（如 ../）時拋 NotFoundError。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)

    with pytest.raises(NotFoundError, match="找不到該圖片"):
        svc.get_local_file_path("../etc/passwd")


@pytest.mark.unit
def test_get_local_file_given_empty_or_dot_segments_will_raise_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_local_file_path：空字串、`.`、`..` 皆視為無效。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)

    for bad in ("", ".", ".."):
        with pytest.raises(NotFoundError, match="找不到該圖片"):
            svc.get_local_file_path(bad)


@pytest.mark.unit
def test_get_local_file_given_missing_file_will_raise_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_local_file_path：檔案不存在於上傳目錄時拋 NotFoundError。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)

    with pytest.raises(NotFoundError, match="找不到該圖片"):
        svc.get_local_file_path("not-exist.png")


@pytest.mark.unit
def test_get_local_file_given_ok_will_return_resolved_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_local_file_path：單一檔名且檔案存在時回傳路徑。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    target = tmp_path / "abc.png"
    target.write_bytes(b"x")

    result = svc.get_local_file_path("abc.png")

    assert result == target
    assert result.exists()


@pytest.mark.unit
def test_get_local_file_given_symlink_outside_upload_dir_will_raise_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """get_local_file_path：檔名對應 symlink 且 resolve 後落於上傳目錄外時拋 NotFoundError。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    outside = tmp_path.parent / "file_outside_upload.txt"
    outside.write_text("x", encoding="utf-8")
    link = tmp_path / "escape.png"
    link.symlink_to(outside)

    with pytest.raises(NotFoundError, match="找不到該圖片"):
        svc.get_local_file_path("escape.png")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_disallowed_content_type_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：非允許圖片 MIME 時拋 BusinessError。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "application/pdf"
    up.filename = "a.pdf"
    up.read = AsyncMock(return_value=b"x")

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await svc.upload_file(1, up, ResourceType.NOTE)

    file_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_no_filename_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：缺少檔名時拋 BusinessError。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = ""
    up.read = AsyncMock(return_value=b"x")

    with pytest.raises(BusinessError, match="缺少檔案名稱"):
        await svc.upload_file(1, up, ResourceType.NOTE)

    file_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_ok_will_write_create_commit(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：寫入暫存目錄、建立 FileResource、commit 並回傳 FileUploadResponse。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)

    mock_db.commit = AsyncMock()
    created = SimpleNamespace(
        id=42,
        url=f"{settings.API_V1_STR}/files/public/{fixed_uuid.hex}.jpg",
        filename="orig.jpg",
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(return_value=created)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "orig.jpg"
    up.read = AsyncMock(return_value=_MIN_JPEG_BYTES)

    result = await svc.upload_file(7, up, ResourceType.EXERCISE)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"
    assert stored.exists()
    assert stored.read_bytes() == _MIN_JPEG_BYTES

    file_repo.create.assert_awaited_once()
    payload = file_repo.create.await_args[0][0]
    assert payload["user_id"] == 7
    assert payload["filename"] == "orig.jpg"
    assert payload["file_type"] == "image/jpeg"
    assert payload["resource_type"] == ResourceType.EXERCISE
    assert payload["resource_id"] == UNBOUND_RESOURCE_ID
    assert payload["url"].endswith(f"/files/public/{fixed_uuid.hex}.jpg")

    mock_db.commit.assert_awaited_once()
    assert result.id == 42
    assert result.filename == "orig.jpg"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_create_fails_will_unlink_disk_and_reraise(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：create 失敗時刪除已寫入磁碟的檔案並向上拋出例外。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)

    mock_db.commit = AsyncMock()
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(side_effect=DatabaseError())
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "orig.jpg"
    up.read = AsyncMock(return_value=_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(DatabaseError):
        await svc.upload_file(7, up, ResourceType.NOTE)

    assert not stored.exists()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_commit_fails_will_unlink_disk_and_reraise(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：commit 失敗時刪除已寫入磁碟的檔案並向上拋出例外。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)

    mock_db.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
    created = SimpleNamespace(
        id=42,
        url=f"{settings.API_V1_STR}/files/public/{fixed_uuid.hex}.jpg",
        filename="orig.jpg",
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(return_value=created)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "orig.jpg"
    up.read = AsyncMock(return_value=_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(RuntimeError, match="commit failed"):
        await svc.upload_file(7, up, ResourceType.NOTE)

    assert not stored.exists()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_oversized_file_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：檔案超過大小限制時應拋 BusinessError，且不寫入檔案或 DB。"""
    from app.features.file.services.file_service import MAX_FILE_SIZE

    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "big.jpg"
    up.read = AsyncMock(return_value=b"x" * (MAX_FILE_SIZE + 1))

    with pytest.raises(BusinessError, match="檔案大小超過限制"):
        await svc.upload_file(1, up, ResourceType.NOTE)

    file_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_fake_image_bytes_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：宣稱 jpeg 但內容非圖片時拋 BusinessError。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "fake.jpg"
    up.read = AsyncMock(return_value=b"not-an-image")

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await svc.upload_file(1, up, ResourceType.NOTE)

    file_repo.create.assert_not_called()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_mime_mismatch_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：內容為 png 但 Content-Type 宣稱 jpeg 時拋 BusinessError。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "x.png"
    up.read = AsyncMock(return_value=png_header)

    with pytest.raises(BusinessError, match="與宣告的圖片格式不一致"):
        await svc.upload_file(1, up, ResourceType.NOTE)

    file_repo.create.assert_not_called()
