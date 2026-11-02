# tests/services/test_admin_file_use_case.py
"""AdminFileUseCase 單元測試（綁定／孤兒聚合與刪除守衛）。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import UploadFile

from app.core.config import settings
from app.core.exceptions import AccessDeniedError, NotFoundError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.file.services.file_service import FileDeletionResult
from app.features.fitness.repositories import ExerciseRepository
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.note.repositories import NoteFileAttachmentRepository
from app.features.nutrition.repositories import FoodItemRepository
from app.features.restaurant.repositories import MenuItemRepository
from app.shared.constants import FilePurpose
from app.shared.types import PaginationResult
from app.use_cases.file import AdminFileUseCase
from app.use_cases.file.schemas import FileAdminSearchParams


def _file_record(
    record_id: int,
    purpose: FilePurpose = FilePurpose.ATTACHMENT,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=record_id,
        user_id=1,
        url=f"{settings.API_V1_STR}/files/public/{record_id}.jpg",
        filename=f"file{record_id}.jpg",
        file_type="image/jpeg",
        purpose=purpose,
        created_at=datetime(2026, 7, 1, tzinfo=UTC),
    )


def _use_case(
    *,
    file_repo: AsyncMock,
    file_service: AsyncMock | None = None,
    note_repo: AsyncMock | None = None,
    food_repo: AsyncMock | None = None,
    exercise_repo: AsyncMock | None = None,
    date_location_repo: AsyncMock | None = None,
    image_transform_job_repo: AsyncMock | None = None,
    menu_item_repo: AsyncMock | None = None,
) -> AdminFileUseCase:
    note = note_repo or AsyncMock(spec=NoteFileAttachmentRepository)
    food = food_repo or AsyncMock(spec=FoodItemRepository)
    exercise = exercise_repo or AsyncMock(spec=ExerciseRepository)
    date_location = date_location_repo or AsyncMock(spec=DateLocationRepository)
    note.file_bound_exists = NoteFileAttachmentRepository.file_bound_exists
    food.file_bound_exists = FoodItemRepository.file_bound_exists
    exercise.file_bound_exists = ExerciseRepository.file_bound_exists
    date_location.file_bound_exists = DateLocationRepository.file_bound_exists
    if date_location_repo is None:
        date_location.list_referenced_file_ids = AsyncMock(return_value=set())
    image_transform_job = image_transform_job_repo or AsyncMock(spec=ImageTransformJobRepository)
    image_transform_job.file_bound_exists = ImageTransformJobRepository.file_bound_exists
    if image_transform_job_repo is None:
        image_transform_job.list_referenced_file_ids = AsyncMock(return_value=set())
    menu_item = menu_item_repo or AsyncMock(spec=MenuItemRepository)
    menu_item.file_bound_exists = MenuItemRepository.file_bound_exists
    if menu_item_repo is None:
        menu_item.list_referenced_file_ids.return_value = set()
    return AdminFileUseCase(
        file_service=file_service or AsyncMock(spec=FileService),
        file_resource_repo=file_repo,
        note_attachment_repo=note,
        food_item_repo=food,
        exercise_repo=exercise,
        date_location_repo=date_location,
        image_transform_job_repo=image_transform_job,
        menu_item_repo=menu_item,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_all_status_will_set_is_bound() -> None:
    """list_admin_files：bound_status=all 時依各 feature projection 設定 is_bound。"""
    bound_record = _file_record(1)
    unbound_record = _file_record(2)
    page_result = PaginationResult(
        items=[bound_record, unbound_record],
        total=2,
        page=1,
        per_page=20,
        total_pages=1,
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(return_value=page_result)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value={1})
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    uc = _use_case(
        file_repo=file_repo,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )
    params = FileAdminSearchParams(page=1, per_page=20, bound_status="all")

    result = await uc.list_admin_files(params)

    note_repo.list_referenced_file_ids.assert_awaited_once_with([1, 2])
    assert result.total == 2
    assert result.items[0].is_bound is True
    assert result.items[1].is_bound is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_orphan_status_will_mark_all_unbound() -> None:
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
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    uc = _use_case(file_repo=file_repo, note_repo=note_repo)
    params = FileAdminSearchParams(bound_status="orphan")

    result = await uc.list_admin_files(params)

    note_repo.list_referenced_file_ids.assert_not_called()
    assert result.items[0].is_bound is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_bound_status_will_mark_all_bound() -> None:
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
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    uc = _use_case(file_repo=file_repo, note_repo=note_repo)
    params = FileAdminSearchParams(bound_status="bound")

    result = await uc.list_admin_files(params)

    note_repo.list_referenced_file_ids.assert_not_called()
    assert result.items[0].is_bound is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_admin_files_given_location_image_will_set_is_bound() -> None:
    """date_invite 地點透過 image_file_id 引用的檔案也要算 is_bound，不能被誤判孤兒。"""
    bound_record = _file_record(1)
    page_result = PaginationResult(items=[bound_record], total=1, page=1, per_page=20, total_pages=1)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(return_value=page_result)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    date_location_repo = AsyncMock(spec=DateLocationRepository)
    date_location_repo.list_referenced_file_ids = AsyncMock(return_value={1})
    uc = _use_case(
        file_repo=file_repo,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
        date_location_repo=date_location_repo,
    )
    params = FileAdminSearchParams(page=1, per_page=20, bound_status="all")

    result = await uc.list_admin_files(params)

    date_location_repo.list_referenced_file_ids.assert_awaited_once_with([1])
    assert result.items[0].is_bound is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_orphans_given_location_image_will_not_delete() -> None:
    """purge_orphans：檔案被 date_invite 地點的 image_file_id 引用時不得清除。"""
    referenced = _file_record(21)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_orphans = AsyncMock(return_value=[referenced])
    file_repo.get_by_ids_for_update = AsyncMock(return_value=[referenced])
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    date_location_repo = AsyncMock(spec=DateLocationRepository)
    date_location_repo.list_referenced_file_ids = AsyncMock(return_value={21})
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=0, failed_urls=[]))
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
        date_location_repo=date_location_repo,
    )

    result = await uc.purge_orphans()

    assert result.deleted_count == 0
    file_service.delete_file_records.assert_awaited_once_with([])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_orphans_given_image_transform_job_file_will_not_delete() -> None:
    """purge_orphans：檔案被圖片轉換 Job 當作原圖或結果圖引用時不得清除。"""
    referenced = _file_record(31)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_orphans = AsyncMock(return_value=[referenced])
    file_repo.get_by_ids_for_update = AsyncMock(return_value=[referenced])
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    image_transform_job_repo = AsyncMock(spec=ImageTransformJobRepository)
    image_transform_job_repo.list_referenced_file_ids = AsyncMock(return_value={31})
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=0, failed_urls=[]))
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
        image_transform_job_repo=image_transform_job_repo,
    )

    result = await uc.purge_orphans()

    assert result.deleted_count == 0
    file_service.delete_file_records.assert_awaited_once_with([])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_file_given_bound_will_raise_access_denied() -> None:
    """delete_file：檔案被引用時拒絕刪除。"""
    record = _file_record(9)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update = AsyncMock(return_value=record)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value={9})
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    file_service = AsyncMock(spec=FileService)
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )

    with pytest.raises(AccessDeniedError, match="仍被使用中"):
        await uc.delete_file(file_id=9, user_id=1)

    file_service.delete_file_records.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_file_given_unbound_will_delegate_to_file_service() -> None:
    """delete_file：未被引用時委派 FileService 刪除 DB 與磁碟。"""
    record = _file_record(11)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update = AsyncMock(return_value=record)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=1, failed_urls=[]))
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )

    result = await uc.delete_file(file_id=11, user_id=1)

    assert result is True
    file_service.delete_file_records.assert_awaited_once_with([record])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_file_given_missing_will_raise_not_found() -> None:
    """delete_file：找不到檔案時拋 NotFoundError。"""
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update = AsyncMock(return_value=None)
    uc = _use_case(file_repo=file_repo)

    with pytest.raises(NotFoundError, match="找不到該檔案"):
        await uc.delete_file(file_id=99, user_id=1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_orphans_given_disk_delete_failure_will_report_failed_files() -> None:
    """purge：DB 已刪除但磁碟刪除失敗的檔案，回傳於 failed_files 供人工清理。"""
    record = _file_record(1)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_orphans = AsyncMock(return_value=[record])
    file_repo.get_by_ids_for_update = AsyncMock(return_value=[record])
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(
        return_value=FileDeletionResult(deleted_count=1, failed_urls=[record.url])
    )
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )

    result = await uc.purge_orphans()

    assert result.deleted_count == 1
    assert result.failed_files == [record.url]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_orphans_given_orphans_will_lock_then_recheck_and_delete_only_still_unbound() -> None:
    first = _file_record(1)
    second = _file_record(2)
    events: list[str] = []
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_orphans = AsyncMock(return_value=[second, first])
    file_repo.get_by_ids_for_update = AsyncMock(side_effect=lambda _: events.append("lock") or [first, second])
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(side_effect=lambda _: events.append("check") or {2})
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=1, failed_urls=[]))
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )

    frozen_now = datetime(2026, 7, 2, 1, tzinfo=UTC)
    with patch("app.use_cases.file.admin_file_use_case.now_utc", return_value=frozen_now):
        result = await uc.purge_orphans()

    assert result.deleted_count == 1
    assert events == ["lock", "check"]
    assert file_repo.get_orphans.await_args.kwargs["created_before"] == frozen_now - timedelta(hours=24)
    file_repo.get_by_ids_for_update.assert_awaited_once_with([1, 2])
    file_service.delete_file_records.assert_awaited_once_with([first])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_orphans_given_candidate_adopted_as_library_before_lock_will_not_delete_it() -> None:
    """初選時仍是 attachment，鎖定重讀後已被收編為 library，不可刪除。"""
    stale_candidate = _file_record(1)
    adopted_after_lock = _file_record(1, purpose=FilePurpose.LIBRARY)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_orphans = AsyncMock(return_value=[stale_candidate])
    file_repo.get_by_ids_for_update = AsyncMock(return_value=[adopted_after_lock])
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=0, failed_urls=[]))
    uc = _use_case(file_repo=file_repo, file_service=file_service)

    result = await uc.purge_orphans()

    assert result.deleted_count == 0
    file_service.delete_file_records.assert_awaited_once_with([])


# ── 素材庫（purpose=library）────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upload_library_file_given_valid_file_will_return_unbound_read_dto() -> None:
    """剛上傳的素材必然還沒被任何內容引用，is_bound 應為 False 而非去查一次資料庫。"""
    record = _file_record(11, purpose=FilePurpose.LIBRARY)
    file_service = AsyncMock(spec=FileService)
    file_service.upload_library_file = AsyncMock(return_value=record)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    uc = _use_case(
        file_repo=AsyncMock(spec=FileResourceRepository),
        file_service=file_service,
        note_repo=note_repo,
    )

    result = await uc.upload_library_file(user_id=1, file=AsyncMock(spec=UploadFile))

    assert result.id == 11
    assert result.purpose == FilePurpose.LIBRARY
    assert result.is_bound is False
    note_repo.list_referenced_file_ids.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_purpose_given_missing_file_will_raise_not_found() -> None:
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update = AsyncMock(return_value=None)
    file_service = AsyncMock(spec=FileService)
    uc = _use_case(file_repo=file_repo, file_service=file_service)

    with pytest.raises(NotFoundError, match="找不到該檔案"):
        await uc.update_purpose(file_id=404, purpose=FilePurpose.LIBRARY)

    file_service.update_purpose.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_purpose_given_existing_file_will_delegate_commit_to_service() -> None:
    """用途只是欄位更新，commit 歸 Service 所有，Use Case 不自行 commit。"""
    record = _file_record(12)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_id_for_update = AsyncMock(return_value=record)
    file_service = AsyncMock(spec=FileService)
    note_repo = AsyncMock(spec=NoteFileAttachmentRepository)
    note_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    food_repo = AsyncMock(spec=FoodItemRepository)
    food_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    exercise_repo = AsyncMock(spec=ExerciseRepository)
    exercise_repo.list_referenced_file_ids = AsyncMock(return_value=set())
    uc = _use_case(
        file_repo=file_repo,
        file_service=file_service,
        note_repo=note_repo,
        food_repo=food_repo,
        exercise_repo=exercise_repo,
    )

    await uc.update_purpose(file_id=12, purpose=FilePurpose.LIBRARY)

    file_service.update_purpose.assert_awaited_once_with(record, FilePurpose.LIBRARY)


_OWNER_REPOS = {
    "note_repo": NoteFileAttachmentRepository,
    "food_repo": FoodItemRepository,
    "exercise_repo": ExerciseRepository,
    "date_location_repo": DateLocationRepository,
    "image_transform_job_repo": ImageTransformJobRepository,
    "menu_item_repo": MenuItemRepository,
}


def _owner_repos_referencing(owner: str, file_id: int) -> dict[str, AsyncMock]:
    """六種 owning-feature repo；只有 owner 回報引用 file_id。"""
    repos: dict[str, AsyncMock] = {}
    for name, repo_class in _OWNER_REPOS.items():
        repo = AsyncMock(spec=repo_class)
        repo.list_referenced_file_ids = AsyncMock(return_value={file_id} if name == owner else set())
        repos[name] = repo
    return repos


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("owner", list(_OWNER_REPOS))
async def test_admin_file_given_each_owner_reference_will_mark_bound_and_block_delete_and_purge(owner: str) -> None:
    """六種引用來源都要讓 list 顯示 is_bound、單檔刪除被拒、purge 保留該檔案。"""
    record = _file_record(5)
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.paginate_admin_files = AsyncMock(
        return_value=PaginationResult(items=[record], total=1, page=1, per_page=20, total_pages=1)
    )
    file_repo.get_by_id_for_update = AsyncMock(return_value=record)
    file_repo.get_orphans = AsyncMock(return_value=[record])
    file_repo.get_by_ids_for_update = AsyncMock(return_value=[record])
    file_service = AsyncMock(spec=FileService)
    file_service.delete_file_records = AsyncMock(return_value=FileDeletionResult(deleted_count=0, failed_urls=[]))
    uc = _use_case(file_repo=file_repo, file_service=file_service, **_owner_repos_referencing(owner, record.id))

    listed = await uc.list_admin_files(FileAdminSearchParams(page=1, per_page=20, bound_status="all"))
    with pytest.raises(AccessDeniedError, match="仍被使用中"):
        await uc.delete_file(file_id=record.id, user_id=None)
    purged = await uc.purge_orphans()

    assert listed.items[0].is_bound is True
    file_service.delete_file_records.assert_awaited_once_with([])
    assert purged.deleted_count == 0
