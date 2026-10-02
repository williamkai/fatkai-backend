from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.fitness.repositories import ExerciseRepository
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.note.repositories import NoteFileAttachmentRepository
from app.features.nutrition.repositories import FoodItemRepository
from app.shared.constants import FilePurpose, ImageTransformStatus
from app.use_cases.image_transform.delete_image_transform import DeleteImageTransformUseCase

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def _use_case() -> DeleteImageTransformUseCase:
    job_repo = AsyncMock(spec=ImageTransformJobRepository)
    job_repo.get_owned_for_update.return_value = SimpleNamespace(
        id=7, user_id=1, status=ImageTransformStatus.SUCCEEDED, source_file_id=3, result_file_id=11
    )
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.get_by_ids_for_update.return_value = [
        SimpleNamespace(id=file_id, user_id=1, purpose=FilePurpose.ATTACHMENT, url=f"/v1/files/public/{file_id}.png")
        for file_id in (3, 11)
    ]
    use_case = DeleteImageTransformUseCase(
        session=AsyncMock(spec=AsyncSession),
        job_repo=job_repo,
        file_repo=file_repo,
        file_service=AsyncMock(spec=FileService),
        note_attachment_repo=AsyncMock(spec=NoteFileAttachmentRepository),
        food_item_repo=AsyncMock(spec=FoodItemRepository),
        exercise_repo=AsyncMock(spec=ExerciseRepository),
        date_location_repo=AsyncMock(spec=DateLocationRepository),
    )
    for repo in (
        job_repo,
        use_case.note_attachment_repo,
        use_case.food_item_repo,
        use_case.exercise_repo,
        use_case.date_location_repo,
    ):
        cast(AsyncMock, repo).list_referenced_file_ids.return_value = set()
    return use_case


@pytest.mark.parametrize(
    "repo_name", ["job_repo", "note_attachment_repo", "food_item_repo", "exercise_repo", "date_location_repo"]
)
async def test_delete_job_given_other_reference_will_preserve_referenced_file(repo_name: str) -> None:
    use_case = _use_case()
    getattr(use_case, repo_name).list_referenced_file_ids.return_value = {11}

    assert await use_case.execute(7, 1) is True

    cast(AsyncMock, use_case.file_repo).delete_by_ids.assert_awaited_once_with([3])
    cast(AsyncMock, use_case.file_service).delete_from_disk.assert_awaited_once_with(["/v1/files/public/3.png"])
    cast(AsyncMock, use_case.session).commit.assert_awaited_once()


@pytest.mark.parametrize("purpose,user_id", [(FilePurpose.LIBRARY, 1), (FilePurpose.ATTACHMENT, 2)])
async def test_delete_job_given_protected_file_will_keep_file(purpose: FilePurpose, user_id: int) -> None:
    use_case = _use_case()
    cast(AsyncMock, use_case.file_repo).get_by_ids_for_update.return_value = [
        SimpleNamespace(id=11, user_id=user_id, purpose=purpose, url="/v1/files/public/11.png")
    ]

    assert await use_case.execute(7, 1) is True

    cast(AsyncMock, use_case.file_repo).delete_by_ids.assert_awaited_once_with([])
    cast(AsyncMock, use_case.file_service).delete_from_disk.assert_awaited_once_with([])
    cast(AsyncMock, use_case.session).commit.assert_awaited_once()


async def test_delete_job_given_missing_files_will_still_commit_job_deletion() -> None:
    use_case = _use_case()
    cast(AsyncMock, use_case.job_repo).get_owned_for_update.return_value.source_file_id = None
    cast(AsyncMock, use_case.job_repo).get_owned_for_update.return_value.result_file_id = None
    cast(AsyncMock, use_case.file_repo).get_by_ids_for_update.return_value = []

    assert await use_case.execute(7, 1) is True

    cast(AsyncMock, use_case.job_repo).delete.assert_awaited_once_with(7)
    cast(AsyncMock, use_case.file_repo).delete_by_ids.assert_awaited_once_with([])
    cast(AsyncMock, use_case.session).commit.assert_awaited_once()


async def test_delete_job_given_commit_failure_will_raise_without_deleting_disk_files() -> None:
    use_case = _use_case()
    cast(AsyncMock, use_case.session).commit.side_effect = DatabaseError()

    with pytest.raises(DatabaseError):
        await use_case.execute(7, 1)

    cast(AsyncMock, use_case.file_service).delete_from_disk.assert_not_awaited()
