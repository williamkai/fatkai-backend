# tests/services/test_file_service.py
"""FileService 單元測試（上傳以 tmp_path／mock 隔離；路徑安全與讀檔）。"""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, BusinessError, DatabaseError, NotFoundError
from app.features.file.repositories import FileResourceRepository
from app.features.file.schemas.file_schema import FileAdminSearchParams
from app.features.file.services import FileService
from app.shared.constants import UNBOUND_RESOURCE_ID, ResourceType
from app.shared.types import PaginationResult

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


def _file_record(
    record_id: int,
    *,
    resource_id: int = UNBOUND_RESOURCE_ID,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=record_id,
        url=f"{settings.API_V1_STR}/files/public/{record_id}.jpg",
        filename=f"file{record_id}.jpg",
        file_type="image/jpeg",
        resource_type=ResourceType.NOTE.value,
        resource_id=resource_id,
        created_at=datetime(2026, 7, 1, tzinfo=UTC),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_all_status_will_set_is_bound(mock_db: AsyncMock) -> None:
    """list_admin_files：bound_status=all 時依 get_bound_file_ids 設定 is_bound。"""
    bound_record = _file_record(1, resource_id=UNBOUND_RESOURCE_ID)
    unbound_record = _file_record(2, resource_id=UNBOUND_RESOURCE_ID)
    page_result = PaginationResult(
        items=[bound_record, unbound_record],
        total=2,
        page=1,
        per_page=20,
        total_pages=1,
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(return_value=page_result)
    file_repo.get_bound_file_ids = AsyncMock(return_value={1})
    svc = FileService(mock_db, file_repo)
    params = FileAdminSearchParams(page=1, per_page=20, bound_status="all")

    result = await svc.list_admin_files(params)

    file_repo.get_bound_file_ids.assert_awaited_once_with([1, 2])
    assert result.total == 2
    assert result.items[0].is_bound is True
    assert result.items[1].is_bound is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_orphan_status_will_mark_all_unbound(mock_db: AsyncMock) -> None:
    """list_admin_files：bound_status=orphan 時當頁 is_bound 皆為 false。"""
    orphan_record = _file_record(3)
    page_result = PaginationResult(
        items=[orphan_record],
        total=1,
        page=1,
        per_page=20,
        total_pages=1,
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(return_value=page_result)
    file_repo.get_bound_file_ids = AsyncMock()
    svc = FileService(mock_db, file_repo)
    params = FileAdminSearchParams(bound_status="orphan")

    result = await svc.list_admin_files(params)

    file_repo.get_bound_file_ids.assert_not_called()
    assert result.items[0].is_bound is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_bound_status_will_mark_all_bound(mock_db: AsyncMock) -> None:
    """list_admin_files：bound_status=bound 時當頁 is_bound 皆為 true。"""
    bound_record = _file_record(4)
    page_result = PaginationResult(
        items=[bound_record],
        total=1,
        page=1,
        per_page=20,
        total_pages=1,
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(return_value=page_result)
    file_repo.get_bound_file_ids = AsyncMock()
    svc = FileService(mock_db, file_repo)
    params = FileAdminSearchParams(bound_status="bound")

    result = await svc.list_admin_files(params)

    file_repo.get_bound_file_ids.assert_not_called()
    assert result.items[0].is_bound is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_file_given_bound_will_raise_access_denied(mock_db: AsyncMock) -> None:
    """delete_file：檔案被引用時拒絕刪除。"""
    record = _file_record(9)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_and_user = AsyncMock(return_value=record)
    file_repo.get_bound_file_ids = AsyncMock(return_value={9})
    svc = FileService(mock_db, file_repo)

    with pytest.raises(AccessDeniedError, match="仍被使用中"):
        await svc.delete_file(file_id=9, user_id=1)

    file_repo.delete_by_ids.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_file_given_unbound_will_delete_disk_and_db(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """delete_file：未被引用時刪除 DB 與磁碟檔案。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    record = _file_record(11)
    stored = tmp_path / "11.jpg"
    stored.write_bytes(b"x")

    mock_db.commit = AsyncMock()
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_and_user = AsyncMock(return_value=record)
    file_repo.get_bound_file_ids = AsyncMock(return_value=set())
    file_repo.delete_by_ids = AsyncMock(return_value=1)
    svc = FileService(mock_db, file_repo)
    svc.delete_from_disk = AsyncMock()

    result = await svc.delete_file(file_id=11, user_id=1)

    assert result is True
    file_repo.delete_by_ids.assert_awaited_once_with([11])
    mock_db.commit.assert_awaited_once()
    svc.delete_from_disk.assert_awaited_once_with([record.url])
