# tests/services/test_file_service.py
"""FileService 單元測試（上傳以 tmp_path／mock 隔離；路徑安全與讀檔）。"""

import asyncio
import io
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import anyio
import pytest
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BusinessError, DatabaseError, FileStorageError, NotFoundError
from app.features.file.constants import ORIGINAL_FILENAME_MAX_LENGTH
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.file.services.file_service import (
    IMAGE_TRANSFORM_SOURCE_POLICY,
    MAX_IMAGE_SIZE,
    MAX_IMAGE_TRANSFORM_SOURCE_SIZE,
)
from app.shared.constants import FilePurpose

# 最小 JPEG 檔頭（通過 magic bytes sniff）
_MIN_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF"


def _svc(mock_db: AsyncMock) -> FileService:
    return FileService(mock_db, AsyncMock(spec=FileResourceRepository))


def _stub_read(content: bytes) -> AsyncMock:
    """模擬 UploadFile.read(size)：依序吐出內容並在結尾回傳 b""。

    FileService 改為串流落檔後會反覆 read 到 EOF 才停；固定 return_value 的 mock 永遠吐同一段
    內容，會讓迴圈一路跑到撞上大小上限，因此測試必須用真的會結束的 stream。
    """
    stream = io.BytesIO(content)

    async def read(size: int = -1) -> bytes:
        return stream.read(None if size < 0 else size)

    return AsyncMock(side_effect=read)


def _stub_upload_file(content: bytes) -> AsyncMock:
    """給直接測落檔的案例用：只需要 read 會結束，其餘欄位不參與。"""
    upload = AsyncMock(spec=UploadFile)
    upload.read = _stub_read(content)
    return upload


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
    up.read = _stub_read(b"x")

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await svc.upload_file(1, up)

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
    up.read = _stub_read(b"x")

    with pytest.raises(BusinessError, match="缺少檔案名稱"):
        await svc.upload_file(1, up)

    file_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_255_char_filename_will_persist(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    filename = "a" * (ORIGINAL_FILENAME_MAX_LENGTH - 4) + ".jpg"
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(
        side_effect=lambda data: SimpleNamespace(id=1, url=data["url"], filename=data["filename"])
    )
    service = FileService(mock_db, file_repo)
    upload = AsyncMock(spec=UploadFile)
    upload.content_type = "image/jpeg"
    upload.filename = filename
    upload.read = _stub_read(_MIN_JPEG_BYTES)

    result = await service.upload_file(1, upload)

    assert result.filename == filename
    assert result.filename is not None
    assert len(result.filename) == ORIGINAL_FILENAME_MAX_LENGTH


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_256_char_filename_will_reject_before_io(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    upload_dir = tmp_path / "uploads"
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", upload_dir)
    file_repo = AsyncMock(spec=FileResourceRepository)
    service = FileService(mock_db, file_repo)
    upload = AsyncMock(spec=UploadFile)
    upload.filename = "a" * (ORIGINAL_FILENAME_MAX_LENGTH + 1)

    with pytest.raises(BusinessError, match="不可超過255字元"):
        await service.upload_file(1, upload)

    upload.read.assert_not_awaited()
    file_repo.create.assert_not_awaited()
    assert not upload_dir.exists()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("control", ["\x00", "\n", "\x7f", "\u0085"])
async def test_upload_file_given_control_character_filename_will_reject_before_io(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    control: str,
) -> None:
    upload_dir = tmp_path / "uploads"
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", upload_dir)
    file_repo = AsyncMock(spec=FileResourceRepository)
    service = FileService(mock_db, file_repo)
    upload = AsyncMock(spec=UploadFile)
    upload.filename = f"bad{control}name.jpg"

    with pytest.raises(BusinessError, match="不可包含控制字元"):
        await service.upload_file(1, upload)

    upload.read.assert_not_awaited()
    file_repo.create.assert_not_awaited()
    assert not upload_dir.exists()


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
    up.read = _stub_read(_MIN_JPEG_BYTES)

    result = await svc.upload_file(7, up)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"
    assert stored.exists()
    assert stored.read_bytes() == _MIN_JPEG_BYTES
    assert set(tmp_path.iterdir()) == {stored}

    file_repo.create.assert_awaited_once()
    payload = file_repo.create.await_args[0][0]
    assert payload["user_id"] == 7
    assert payload["filename"] == "orig.jpg"
    assert payload["file_type"] == "image/jpeg"
    assert payload["url"].endswith(f"/files/public/{fixed_uuid.hex}.jpg")
    assert payload["purpose"] == FilePurpose.ATTACHMENT  # 一般上傳必為可被 purge 的附件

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

    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(side_effect=DatabaseError())
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "orig.jpg"
    up.read = _stub_read(_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(DatabaseError):
        await svc.upload_file(7, up)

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
    monkeypatch.setattr(FileService, "_file_row_matches_url", AsyncMock(return_value=False))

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
    up.read = _stub_read(_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(RuntimeError, match="commit failed"):
        await svc.upload_file(7, up)

    assert not stored.exists()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_commit_and_verifier_fail_will_keep_file_and_raise_commit_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """commit 失敗後 row 驗證也失敗：狀態未知時保留檔案，並拋出原始 commit 錯誤而非驗證錯誤。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)
    monkeypatch.setattr(FileService, "_file_row_matches_url", AsyncMock(side_effect=RuntimeError("verifier failed")))
    mock_db.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(
        return_value=SimpleNamespace(
            id=42, url=f"{settings.API_V1_STR}/files/public/{fixed_uuid.hex}.jpg", filename="orig.jpg"
        )
    )
    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "orig.jpg"
    up.read = _stub_read(_MIN_JPEG_BYTES)

    with pytest.raises(RuntimeError, match="commit failed"):
        await FileService(mock_db, file_repo).upload_file(7, up)

    assert (tmp_path / f"{fixed_uuid.hex}.jpg").exists()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_commit_cancelled_will_unlink_disk_and_reraise(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """CancelledError 是 BaseException 而非 Exception，commit 取消時仍必須觸發清理判斷。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)
    monkeypatch.setattr(FileService, "_file_row_matches_url", AsyncMock(return_value=False))

    mock_db.commit = AsyncMock(side_effect=asyncio.CancelledError())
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
    up.read = _stub_read(_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(asyncio.CancelledError):
        await svc.upload_file(7, up)

    assert not stored.exists()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_commit_cancelled_but_actually_persisted_will_keep_disk_file(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    commit 結果不確定時不可盲目刪檔：獨立連線確認 row 已落地（如 CancelledError 前伺服器端已完成 commit）則保留有效檔。
    """
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)
    monkeypatch.setattr(FileService, "_file_row_matches_url", AsyncMock(return_value=True))

    mock_db.commit = AsyncMock(side_effect=asyncio.CancelledError())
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
    up.read = _stub_read(_MIN_JPEG_BYTES)

    stored = tmp_path / f"{fixed_uuid.hex}.jpg"

    with pytest.raises(asyncio.CancelledError):
        await svc.upload_file(7, up)

    assert stored.exists()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_write_stream_given_partial_write_failure_will_remove_temp_and_raise_typed_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target = tmp_path / "final.jpg"
    original_write = anyio.AsyncFile.write

    async def partial_write(file_handle: anyio.AsyncFile[bytes], content: bytes) -> int:
        await original_write(file_handle, content[:3])
        raise OSError("disk full")

    monkeypatch.setattr(anyio.AsyncFile, "write", partial_write)

    with pytest.raises(FileStorageError) as exc_info:
        await FileService._write_stream(
            target, file=_stub_upload_file(b""), head=_MIN_JPEG_BYTES, max_size=MAX_IMAGE_SIZE
        )

    assert isinstance(exc_info.value.__cause__, OSError)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_write_stream_given_task_cancellation_will_remove_partial_temp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target = tmp_path / "final.jpg"
    started = asyncio.Event()
    blocked = asyncio.Event()
    original_write = anyio.AsyncFile.write

    async def blocking_write(file_handle: anyio.AsyncFile[bytes], content: bytes) -> int:
        await original_write(file_handle, content[:3])
        started.set()
        await blocked.wait()
        return len(content)

    monkeypatch.setattr(anyio.AsyncFile, "write", blocking_write)
    task = asyncio.create_task(
        FileService._write_stream(target, file=_stub_upload_file(b""), head=_MIN_JPEG_BYTES, max_size=MAX_IMAGE_SIZE)
    )
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_write_stream_given_atomic_replace_failure_will_remove_temp_and_raise_typed_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target = tmp_path / "final.jpg"
    replace = AsyncMock(side_effect=OSError("rename failed"))
    monkeypatch.setattr(anyio.Path, "replace", replace)

    with pytest.raises(FileStorageError) as exc_info:
        await FileService._write_stream(
            target, file=_stub_upload_file(b""), head=_MIN_JPEG_BYTES, max_size=MAX_IMAGE_SIZE
        )

    assert isinstance(exc_info.value.__cause__, OSError)
    replace.assert_awaited_once()
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_cleanup_failure_will_preserve_primary_database_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)
    monkeypatch.setattr(anyio.Path, "unlink", AsyncMock(side_effect=PermissionError("denied")))
    primary_error = DatabaseError()
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(side_effect=primary_error)
    service = FileService(mock_db, file_repo)
    upload = AsyncMock(spec=UploadFile)
    upload.content_type = "image/jpeg"
    upload.filename = "orig.jpg"
    upload.read = _stub_read(_MIN_JPEG_BYTES)

    with pytest.raises(DatabaseError) as exc_info:
        await service.upload_file(7, upload)

    assert exc_info.value is primary_error
    assert (tmp_path / f"{fixed_uuid.hex}.jpg").exists()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_read_io_failure_will_raise_typed_error_before_database(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    service = FileService(mock_db, file_repo)
    upload = AsyncMock(spec=UploadFile)
    upload.filename = "orig.jpg"
    upload.read = AsyncMock(side_effect=OSError("read failed"))

    with pytest.raises(FileStorageError) as exc_info:
        await service.upload_file(7, upload)

    assert isinstance(exc_info.value.__cause__, OSError)
    file_repo.create.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_oversized_file_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """upload_file：檔案超過大小限制時應拋 BusinessError，且不寫入檔案或 DB。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "big.jpg"
    up.read = _stub_read(_MIN_JPEG_BYTES + b"x" * MAX_IMAGE_SIZE)

    with pytest.raises(BusinessError, match="檔案大小超過限制"):
        await svc.upload_file(1, up)

    file_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_store_upload_given_image_transform_policy_will_allow_file_over_default_limit(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """圖片轉換原圖政策：超過一般 10 MB 上限但在 50 MB 內可落檔；超過 50 MB 仍拒絕。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    svc = FileService(mock_db, AsyncMock(spec=FileResourceRepository))

    ok = AsyncMock(spec=UploadFile)
    ok.content_type = "image/jpeg"
    ok.filename = "phone.jpg"
    ok.read = _stub_read(_MIN_JPEG_BYTES + b"x" * (MAX_IMAGE_SIZE + 1))
    stored = await svc._store_upload(ok, IMAGE_TRANSFORM_SOURCE_POLICY)
    assert stored.file_type == "image/jpeg"

    too_big = AsyncMock(spec=UploadFile)
    too_big.content_type = "image/jpeg"
    too_big.filename = "huge.jpg"
    too_big.read = _stub_read(_MIN_JPEG_BYTES + b"x" * MAX_IMAGE_TRANSFORM_SOURCE_SIZE)
    with pytest.raises(BusinessError, match="檔案大小超過限制（最大 50 MB）"):
        await svc._store_upload(too_big, IMAGE_TRANSFORM_SOURCE_POLICY)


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
    up.read = _stub_read(b"not-an-image")

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await svc.upload_file(1, up)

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
    up.read = _stub_read(png_header)

    with pytest.raises(BusinessError, match="與宣告的格式不一致"):
        await svc.upload_file(1, up)

    file_repo.create.assert_not_called()


# ── 素材庫上傳（影片與分型別大小上限）─────────────────────────────────────────

# 最小 MP4 檔頭（box size + ftyp + isom brand，通過 magic bytes sniff）
_MIN_MP4_BYTES = (32).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\x00" * 16


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_library_file_given_mp4_will_persist_as_library_purpose(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """素材庫上傳影片：落檔為 .mp4，且 purpose 必須是 library，否則會被孤兒清除掃掉。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr("app.features.file.services.file_service.uuid.uuid4", lambda: fixed_uuid)

    created = SimpleNamespace(id=7, url=f"{settings.API_V1_STR}/files/public/{fixed_uuid.hex}.mp4")
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(return_value=created)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "video/mp4"
    up.filename = "clip.mp4"
    up.read = _stub_read(_MIN_MP4_BYTES)

    result = await svc.upload_library_file(1, up)

    assert result is created
    file_data = file_repo.create.await_args.args[0]
    assert file_data["purpose"] == FilePurpose.LIBRARY
    assert file_data["file_type"] == "video/mp4"
    assert (tmp_path / f"{fixed_uuid.hex}.mp4").exists()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_file_given_video_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """一般上傳仍只收圖片；食物與運動代表圖不該能被塞進影片。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "video/mp4"
    up.filename = "clip.mp4"
    up.read = _stub_read(_MIN_MP4_BYTES)

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await svc.upload_file(1, up)

    file_repo.create.assert_not_called()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_library_file_given_oversized_image_will_not_use_video_limit(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """大小上限依實際判定的型別決定：圖片不能因為走素材庫就吃到影片的額度。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "image/jpeg"
    up.filename = "huge.jpg"
    up.read = _stub_read(_MIN_JPEG_BYTES + b"x" * MAX_IMAGE_SIZE)

    with pytest.raises(BusinessError, match="檔案大小超過限制"):
        await svc.upload_library_file(1, up)

    file_repo.create.assert_not_called()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_library_file_given_generic_content_type_will_accept(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """部分瀏覽器與 OS 傳影片時送 application/octet-stream；沒表態不該當成型別不一致。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(return_value=SimpleNamespace(id=9, url="/v1/files/public/x.mp4"))
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = "application/octet-stream"
    up.filename = "clip.mp4"
    up.read = _stub_read(_MIN_MP4_BYTES)

    await svc.upload_library_file(1, up)

    assert file_repo.create.await_args.args[0]["file_type"] == "video/mp4"


# 最小 AVIF 檔頭（box size + ftyp + avif brand + minor version + compatible brands）
_MIN_AVIF_BYTES = (28).to_bytes(4, "big") + b"ftyp" + b"avif" + b"\x00" * 4 + b"mif1miafMA1B"


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("content_type", ["image/avif", "application/octet-stream"])
async def test_upload_file_given_avif_will_persist_with_avif_extension(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    content_type: str,
) -> None:
    """AVIF 依檔頭判定；瀏覽器給不出型別時送 octet-stream 也要放行，副檔名一律由後端決定。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.create = AsyncMock(return_value=SimpleNamespace(id=5, url="/v1/files/public/x.avif"))
    svc = FileService(mock_db, file_repo)

    up = AsyncMock(spec=UploadFile)
    up.content_type = content_type
    up.filename = "photo.avif"
    up.read = _stub_read(_MIN_AVIF_BYTES)

    await svc._upload_file_uncommitted(user_id=1, file=up)

    payload = file_repo.create.await_args.args[0]
    assert payload["file_type"] == "image/avif"
    assert payload["url"].endswith(".avif")
    assert [p.suffix for p in tmp_path.iterdir()] == [".avif"]


# ── worker 產出圖片登記 ──────────────────────────────────────────────────────

_GENERATED_PNG_NAME = "c" * 32 + ".png"
_MIN_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_generated_image_given_valid_png_will_create_attachment_record(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """worker 產出檔名與檔頭皆合法時，以結果圖 URL 建立 attachment FileResource。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    (tmp_path / _GENERATED_PNG_NAME).write_bytes(_MIN_PNG_BYTES)
    file_repo = AsyncMock(spec=FileResourceRepository)
    svc = FileService(mock_db, file_repo)

    await svc.register_generated_image_uncommitted(5, _GENERATED_PNG_NAME)

    created = file_repo.create.await_args.args[0]
    assert created == {
        "user_id": 5,
        "url": f"{settings.API_V1_STR}/files/public/{_GENERATED_PNG_NAME}",
        "filename": _GENERATED_PNG_NAME,
        "file_type": "image/png",
        "purpose": FilePurpose.ATTACHMENT,
    }


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("filename", ["../etc/passwd", "c" * 32 + ".gif", "C" * 32 + ".png", "x.png"])
async def test_register_generated_image_given_invalid_filename_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    filename: str,
) -> None:
    """worker 回報的檔名不是「32 位小寫 hex + 靜態圖片副檔名」時一律拒絕，不碰檔案系統。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    file_repo = AsyncMock(spec=FileResourceRepository)

    with pytest.raises(BusinessError, match="檔名格式不正確"):
        await FileService(mock_db, file_repo).register_generated_image_uncommitted(5, filename)

    file_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_generated_image_given_non_image_content_will_raise_business_error(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """副檔名是 .png 但檔頭不是 PNG 時拒絕，不信任 worker。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    (tmp_path / _GENERATED_PNG_NAME).write_bytes(_MIN_JPEG_BYTES)
    file_repo = AsyncMock(spec=FileResourceRepository)

    with pytest.raises(BusinessError, match="不是有效的圖片格式"):
        await FileService(mock_db, file_repo).register_generated_image_uncommitted(5, _GENERATED_PNG_NAME)

    file_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_generated_image_given_missing_file_will_raise_not_found(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)

    with pytest.raises(NotFoundError):
        await _svc(mock_db).register_generated_image_uncommitted(5, _GENERATED_PNG_NAME)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_discard_generated_file_given_valid_and_invalid_names_will_only_delete_valid(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """合法檔名的產出檔會被刪除；格式不符的檔名不動任何檔案。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    (tmp_path / _GENERATED_PNG_NAME).write_bytes(_MIN_PNG_BYTES)
    (tmp_path / "keep.png").write_bytes(_MIN_PNG_BYTES)
    svc = _svc(mock_db)

    await svc.discard_generated_file(_GENERATED_PNG_NAME)
    await svc.discard_generated_file("keep.png")

    assert [path.name for path in tmp_path.iterdir()] == ["keep.png"]


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("registered", [True, False])
async def test_discard_unregistered_generated_file_given_registration_status_will_only_delete_unregistered(
    registered: bool,
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    output = tmp_path / _GENERATED_PNG_NAME
    output.write_bytes(_MIN_PNG_BYTES)
    repo = AsyncMock(spec=FileResourceRepository)
    url = f"{settings.API_V1_STR}/files/public/{_GENERATED_PNG_NAME}"
    repo.list_existing_urls.return_value = {url} if registered else set()

    await FileService(mock_db, repo).discard_unregistered_generated_file(_GENERATED_PNG_NAME)

    assert output.exists() is registered
    repo.list_existing_urls.assert_awaited_once_with([url])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_discard_unregistered_generated_file_given_lookup_failure_will_raise_and_keep_output(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    output = tmp_path / _GENERATED_PNG_NAME
    output.write_bytes(_MIN_PNG_BYTES)
    repo = AsyncMock(spec=FileResourceRepository)
    repo.list_existing_urls.side_effect = DatabaseError()

    with pytest.raises(DatabaseError):
        await FileService(mock_db, repo).discard_unregistered_generated_file(_GENERATED_PNG_NAME)

    assert output.read_bytes() == _MIN_PNG_BYTES


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_from_disk_given_one_unlink_fails_will_continue_and_return_failed_urls(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """DB 已 commit 後刪磁碟：單一檔案失敗不中止其他檔案，回傳失敗 URL 供人工清理；缺檔視為已刪。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    (tmp_path / "locked.png").mkdir()  # 目錄無法 unlink，模擬權限等 OSError
    (tmp_path / "ok.png").write_bytes(b"x")
    urls = [f"{settings.API_V1_STR}/files/public/{name}" for name in ("locked.png", "ok.png", "missing.png")]

    failed = await FileService(mock_db, AsyncMock(spec=FileResourceRepository)).delete_from_disk(urls)

    assert failed == [urls[0]]
    assert not (tmp_path / "ok.png").exists()


def _file_record(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {"id": 7, "user_id": 1, "purpose": FilePurpose.ATTACHMENT}
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_referenceable_file_given_own_file_will_return_locked_record() -> None:
    """引用者自己上傳的檔案可被引用，並以鎖定讀取取得。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    record = _file_record(user_id=1)
    svc.file_resource_repo.get_by_id_for_update = AsyncMock(return_value=record)

    result = await svc.get_referenceable_file_for_update(user_id=1, file_id=7)

    assert result is record
    svc.file_resource_repo.get_by_id_for_update.assert_awaited_once_with(7)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_referenceable_file_given_library_asset_of_other_user_will_return_record() -> None:
    """Admin 上傳的素材庫資產（purpose=library）可被任何 User 引用。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    record = _file_record(user_id=99, purpose=FilePurpose.LIBRARY)
    svc.file_resource_repo.get_by_id_for_update = AsyncMock(return_value=record)

    result = await svc.get_referenceable_file_for_update(user_id=1, file_id=7)

    assert result is record


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_referenceable_file_given_foreign_attachment_will_raise_not_found() -> None:
    """他人的一般附件回與不存在相同的 404，不洩漏該 id 是否存在。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    svc.file_resource_repo.get_by_id_for_update = AsyncMock(return_value=_file_record(user_id=99))

    with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
        await svc.get_referenceable_file_for_update(user_id=1, file_id=7)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_referenceable_file_given_missing_file_will_raise_not_found() -> None:
    """檔案不存在（含已被 purge）同樣回 404。"""
    svc = _svc(AsyncMock(spec=AsyncSession))
    svc.file_resource_repo.get_by_id_for_update = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
        await svc.get_referenceable_file_for_update(user_id=1, file_id=7)


def _age_file(path: Path, seconds: float) -> None:
    import os
    import time

    old = time.time() - seconds
    os.utime(path, (old, old))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_generated_files_given_old_unregistered_webp_will_delete_only_that_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """超過保留時間、DB 沒有 FileResource 的 worker 產出檔要被清掉；已登記或太新的不動。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    orphan, registered, fresh = (f"{uuid.uuid4().hex}.webp" for _ in range(3))
    other_ext, unrelated = f"{uuid.uuid4().hex}.pdf", "notes.webp"
    for name in (orphan, registered, fresh, other_ext, unrelated):
        (tmp_path / name).write_bytes(b"x")
    for name in (orphan, registered, other_ext, unrelated):
        _age_file(tmp_path / name, 3 * 3600)
    svc = _svc(AsyncMock(spec=AsyncSession))
    registered_url = f"{settings.API_V1_STR}/files/public/{registered}"
    svc.file_resource_repo.list_existing_urls = AsyncMock(return_value={registered_url})

    removed = await svc.purge_unregistered_generated_files(min_age_seconds=3600)

    assert removed == 1
    assert not (tmp_path / orphan).exists()
    for name in (registered, fresh, other_ext, unrelated):
        assert (tmp_path / name).exists()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_generated_files_given_stale_worker_temp_file_will_delete_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """worker 被強制終止時遺留的隱藏暫存檔（.<name>.<hex>.tmp）超過保留時間也要清掉。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    stale = f".{uuid.uuid4().hex}.webp.{uuid.uuid4().hex}.tmp"
    (tmp_path / stale).write_bytes(b"x")
    _age_file(tmp_path / stale, 3 * 3600)
    svc = _svc(AsyncMock(spec=AsyncSession))
    svc.file_resource_repo.list_existing_urls = AsyncMock(return_value=set())

    removed = await svc.purge_unregistered_generated_files(min_age_seconds=3600)

    assert removed == 1
    assert not (tmp_path / stale).exists()
