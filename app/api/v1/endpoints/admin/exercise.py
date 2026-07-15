from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentSuperUser, ManagePublicExerciseImageUseCaseDep
from app.api.v1.docs.admin import exercise as admin_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.fitness.schemas.exercise_schema import ExerciseImageSyncResult
from app.shared.base_schema import ResponseSchema

router = APIRouter()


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
    image = await use_case.patch_image(exercise_id=exercise_id, admin_user_id=current_user.user_id, file=data.file)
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
