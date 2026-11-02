"""Menu Item 圖片 Use Case：寫入菜色失敗後補償清理（issue #17 情境 5）。"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Never
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile

from app.core.exceptions import DatabaseError
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.restaurant.models import MenuItem
from app.features.restaurant.repositories import MenuItemRepository
from app.features.restaurant.use_cases import ManageMenuItemImageUseCase

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]
_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF"


@pytest.mark.parametrize("has_image", [False, True], ids=["attach", "replace"])
async def test_upload_menu_item_image_given_db_update_failure_will_cleanup_new_file(
    mock_db: AsyncMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_image: bool
) -> None:
    """以實際落檔與清理驗證補償；替換失敗時舊檔仍保留，原始錯誤繼續拋出。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    old_path = tmp_path / "previous.jpg"
    if has_image:
        old_path.write_bytes(_JPEG)
    record = SimpleNamespace(id=31, url="/v1/files/public/previous.jpg", filename="previous.jpg")
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update.return_value = record
    file_repo.create.side_effect = _create_file_record
    file_repo.update_instance.side_effect = _update_file_record
    menu_repo = AsyncMock(spec=MenuItemRepository)
    menu_repo.get_by_id_for_update.return_value = SimpleNamespace(id=11, image_file_id=31 if has_image else None)
    primary_error = DatabaseError()

    async def fail_update(_item: MenuItem, _changes: dict[str, Any]) -> Never:
        assert len(list(tmp_path.iterdir())) == (2 if has_image else 1)
        raise primary_error

    menu_repo.update_instance.side_effect = fail_update
    use_case = ManageMenuItemImageUseCase(mock_db, menu_repo, FileService(mock_db, file_repo))
    upload = AsyncMock(spec=UploadFile)
    upload.filename = "new.jpg"
    upload.content_type = "image/jpeg"
    upload.read.side_effect = [_JPEG, b""]

    with pytest.raises(DatabaseError) as exc_info:
        await use_case.patch_image(menu_item_id=11, actor_user_id=7, file=upload)

    assert exc_info.value is primary_error
    assert set(tmp_path.iterdir()) == ({old_path} if has_image else set())
    if has_image:
        assert old_path.read_bytes() == _JPEG
    mock_db.commit.assert_not_awaited()


async def _create_file_record(data: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(id=31, **data)


async def _update_file_record(record: SimpleNamespace, changes: dict[str, Any]) -> SimpleNamespace:
    vars(record).update(changes)
    return record
