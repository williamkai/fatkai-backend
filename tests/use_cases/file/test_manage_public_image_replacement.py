from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile

from app.features.file.services import FileService
from app.features.fitness.repositories import ExerciseRepository
from app.features.fitness.use_cases import ManagePublicExerciseImageUseCase
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.use_cases import ManagePublicFoodItemImageUseCase


def _upload() -> AsyncMock:
    upload = AsyncMock(spec=UploadFile)
    upload.filename = "new.png"
    return upload


def _file_record() -> SimpleNamespace:
    return SimpleNamespace(id=31, url="/v1/files/public/new.png", filename="new.png")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_food_image_replacement_given_existing_image_will_lock_root_then_file(
    mock_db: AsyncMock,
) -> None:
    events: list[str] = []
    root = SimpleNamespace(id=11, is_public=True, parent_id=None, image_file_id=31)
    file_record = _file_record()
    food_repo = AsyncMock(spec=FoodItemRepository)
    file_service = AsyncMock(spec=FileService)
    food_repo.get_by_id_for_update = AsyncMock(side_effect=lambda _: events.append("root") or root)
    file_service.get_file_by_id_for_update = AsyncMock(side_effect=lambda _: events.append("file") or file_record)
    file_service._replace_file_uncommitted = AsyncMock(side_effect=lambda *_: events.append("replace") or "/old")
    file_service.commit_or_cleanup = AsyncMock(side_effect=lambda *_: events.append("commit"))
    file_service.delete_from_disk = AsyncMock(side_effect=lambda _: events.append("delete"))
    use_case = ManagePublicFoodItemImageUseCase(mock_db, food_repo, file_service)

    result = await use_case.patch_image(food_id=11, admin_user_id=7, file=_upload())

    assert events == ["root", "file", "replace", "commit", "delete"]
    assert (result.id, result.url) == (31, "/v1/files/public/new.png")
    food_repo.get_by_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_exercise_image_replacement_given_existing_image_will_lock_root_then_file(
    mock_db: AsyncMock,
) -> None:
    events: list[str] = []
    root = SimpleNamespace(id=12, is_public=True, parent_id=None, image_file_id=31)
    file_record = _file_record()
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    file_service = AsyncMock(spec=FileService)
    exercise_repo.get_by_id_for_update = AsyncMock(side_effect=lambda _: events.append("root") or root)
    file_service.get_file_by_id_for_update = AsyncMock(side_effect=lambda _: events.append("file") or file_record)
    file_service._replace_file_uncommitted = AsyncMock(side_effect=lambda *_: events.append("replace") or "/old")
    file_service.commit_or_cleanup = AsyncMock(side_effect=lambda *_: events.append("commit"))
    file_service.delete_from_disk = AsyncMock(side_effect=lambda _: events.append("delete"))
    use_case = ManagePublicExerciseImageUseCase(mock_db, exercise_repo, file_service)

    result = await use_case.patch_image(exercise_id=12, admin_user_id=7, file=_upload())

    assert events == ["root", "file", "replace", "commit", "delete"]
    assert (result.id, result.url) == (31, "/v1/files/public/new.png")
    exercise_repo.get_by_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_food_image_attach_given_empty_locked_root_will_not_use_stale_read(
    mock_db: AsyncMock,
) -> None:
    root = SimpleNamespace(id=11, is_public=True, parent_id=None, image_file_id=None)
    file_record = _file_record()
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=root)
    food_repo.update_instance = AsyncMock(return_value=root)
    file_service = AsyncMock(spec=FileService)
    file_service._upload_file_uncommitted = AsyncMock(return_value=file_record)
    file_service.commit_or_cleanup = AsyncMock()
    use_case = ManagePublicFoodItemImageUseCase(mock_db, food_repo, file_service)

    result = await use_case.patch_image(food_id=11, admin_user_id=7, file=_upload())

    assert result.id == 31
    food_repo.get_by_id_for_update.assert_awaited_once_with(11)
    food_repo.get_by_id.assert_not_called()
    file_service.get_file_by_id_for_update.assert_not_called()
    food_repo.update_instance.assert_awaited_once_with(root, {"image_file_id": 31})
    file_service.commit_or_cleanup.assert_awaited_once_with(31, file_record.url)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_food_image_replacement_given_commit_failure_will_preserve_primary_error(
    mock_db: AsyncMock,
) -> None:
    """commit_or_cleanup 內部的清理判斷已由 FileService 自身負責並覆蓋測試；這裡只驗證 Use Case
    正確傳遞原始例外，且失敗時不可繼續刪除舊圖（新圖是否真的落地未知，舊圖仍可能是唯一有效檔）。"""
    root = SimpleNamespace(id=11, is_public=True, parent_id=None, image_file_id=31)
    file_record = _file_record()
    primary_error = RuntimeError("commit failed")
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.get_by_id_for_update = AsyncMock(return_value=root)
    file_service = AsyncMock(spec=FileService)
    file_service.get_file_by_id_for_update = AsyncMock(return_value=file_record)
    file_service._replace_file_uncommitted = AsyncMock(return_value="/v1/files/public/old.png")
    file_service.commit_or_cleanup = AsyncMock(side_effect=primary_error)
    use_case = ManagePublicFoodItemImageUseCase(mock_db, food_repo, file_service)

    with pytest.raises(RuntimeError) as exc_info:
        await use_case.patch_image(food_id=11, admin_user_id=7, file=_upload())

    assert exc_info.value is primary_error
    file_service.commit_or_cleanup.assert_awaited_once_with(31, file_record.url)
    file_service.delete_from_disk.assert_not_called()
