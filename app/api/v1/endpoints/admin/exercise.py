from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentSuperUser, ExerciseServiceDep, ManagePublicExerciseImageUseCaseDep
from app.api.v1.docs.admin import exercise as admin_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.fitness.schemas.exercise_schema import (
    AdminExerciseSearchParams,
    ExerciseImageBulkSyncResult,
    ExerciseImageSyncResult,
    ExerciseRead,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[ExerciseRead],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_exercises(
    service: ExerciseServiceDep,
    params: AdminExerciseSearchParams = Depends(),
) -> PageResponseSchema[ExerciseRead]:
    result = await service.search_exercises_for_admin(params)
    return PageResponseSchema[ExerciseRead](data=result)


@router.patch(
    "/{exercise_id}/image",
    response_model=ResponseSchema[FileUploadResponse],
    summary=admin_doc.PATCH_IMAGE_SUMMARY,
    description=admin_doc.PATCH_IMAGE_DESC,
    responses=admin_doc.PATCH_IMAGE_RESPONSES,
)
async def patch_exercise_image(
    exercise_id: int,
    use_case: ManagePublicExerciseImageUseCaseDep,
    current_user: CurrentSuperUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    image = await use_case.patch_image(exercise_id=exercise_id, actor_user_id=current_user.user_id, file=data.file)
    return ResponseSchema[FileUploadResponse](data=image)


@router.post(
    "/{exercise_id}/image/sync-forks",
    response_model=ResponseSchema[ExerciseImageSyncResult],
    summary=admin_doc.SYNC_IMAGE_SUMMARY,
    description=admin_doc.SYNC_IMAGE_DESC,
    responses=admin_doc.SYNC_IMAGE_RESPONSES,
)
async def sync_exercise_image_to_forks(
    exercise_id: int,
    use_case: ManagePublicExerciseImageUseCaseDep,
) -> ResponseSchema[ExerciseImageSyncResult]:
    result = await use_case.sync_empty_forks(exercise_id)
    return ResponseSchema[ExerciseImageSyncResult](data=result)


@router.post(
    "/image/sync-forks",
    response_model=ResponseSchema[ExerciseImageBulkSyncResult],
    summary=admin_doc.BULK_SYNC_IMAGE_SUMMARY,
    description=admin_doc.BULK_SYNC_IMAGE_DESC,
    responses=admin_doc.BULK_SYNC_IMAGE_RESPONSES,
)
async def bulk_sync_exercise_images_to_forks(
    use_case: ManagePublicExerciseImageUseCaseDep,
    dry_run: bool = Query(False, description="true 時僅預覽統計，不寫入"),
) -> ResponseSchema[ExerciseImageBulkSyncResult]:
    result = await use_case.sync_all_empty_forks(dry_run)
    return ResponseSchema[ExerciseImageBulkSyncResult](data=result)
