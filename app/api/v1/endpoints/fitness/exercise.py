from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, ExerciseServiceDep, ManageOwnExerciseImageUseCaseDep, require_module
from app.api.v1.docs.fitness import exercise as exercise_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.fitness.schemas.exercise_schema import (
    ExerciseCreate,
    ExerciseRead,
    ExerciseSearchParams,
    ExerciseSyncParams,
    ExerciseSyncRead,
    ExerciseUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.EXERCISE_LIB))])


@router.get(
    "/",
    response_model=PageResponseSchema[ExerciseRead],
    summary=exercise_doc.SEARCH_SUMMARY,
    description=exercise_doc.SEARCH_DESC,
    responses=exercise_doc.SEARCH_RESPONSES,
)
async def search_exercises(
    service: ExerciseServiceDep,
    current_user: CurrentUser,
    params: ExerciseSearchParams = Depends(),
) -> PageResponseSchema[ExerciseRead]:
    result = await service.search_exercises(user_id=current_user.user_id, params=params)
    return PageResponseSchema[ExerciseRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[ExerciseSyncRead],
    summary=exercise_doc.SYNC_SUMMARY,
    description=exercise_doc.SYNC_DESC,
    responses=exercise_doc.SYNC_RESPONSES,
)
async def sync_exercises(
    service: ExerciseServiceDep,
    current_user: CurrentUser,
    params: ExerciseSyncParams = Depends(),
) -> PageResponseSchema[ExerciseSyncRead]:
    result = await service.sync_exercises(user_id=current_user.user_id, params=params)
    return PageResponseSchema[ExerciseSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.CREATE_SUMMARY,
    description=exercise_doc.CREATE_DESC,
    responses=exercise_doc.CREATE_RESPONSES,
)
async def create_exercise(
    data: ExerciseCreate, service: ExerciseServiceDep, current_user: CurrentUser
) -> ResponseSchema[ExerciseRead]:
    new_exercise = await service.create_exercise(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[ExerciseRead](data=new_exercise)


@router.get(
    "/{exercise_id}",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.GET_SUMMARY,
    description=exercise_doc.GET_DESC,
    responses=exercise_doc.GET_RESPONSES,
)
async def get_exercise(
    exercise_id: int, service: ExerciseServiceDep, current_user: CurrentUser
) -> ResponseSchema[ExerciseRead]:
    exercise = await service.get_exercise_by_id(exercise_id=exercise_id, current_user=current_user)
    return ResponseSchema[ExerciseRead](data=exercise)


@router.patch(
    "/{exercise_id}",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.UPDATE_SUMMARY,
    description=exercise_doc.UPDATE_DESC,
    responses=exercise_doc.UPDATE_RESPONSES,
)
async def update_exercise(
    exercise_id: int, data: ExerciseUpdate, service: ExerciseServiceDep, current_user: CurrentUser
) -> ResponseSchema[ExerciseRead]:
    updated_exercise = await service.update_exercise(exercise_id=exercise_id, current_user=current_user, obj_in=data)
    return ResponseSchema[ExerciseRead](data=updated_exercise)


@router.delete(
    "/{exercise_id}",
    response_model=ResponseSchema[bool],
    summary=exercise_doc.DELETE_SUMMARY,
    description=exercise_doc.DELETE_DESC,
    responses=exercise_doc.DELETE_RESPONSES,
)
async def delete_exercise(
    exercise_id: int, service: ExerciseServiceDep, current_user: CurrentUser
) -> ResponseSchema[bool]:
    result = await service.delete_exercise(exercise_id=exercise_id, current_user=current_user)
    return ResponseSchema[bool](data=result)


@router.patch(
    "/{exercise_id}/image",
    response_model=ResponseSchema[FileUploadResponse],
    summary=exercise_doc.PATCH_IMAGE_SUMMARY,
    description=exercise_doc.PATCH_IMAGE_DESC,
    responses=exercise_doc.PATCH_IMAGE_RESPONSES,
    dependencies=[Depends(require_module(ModuleCode.FILES))],
)
async def patch_exercise_image(
    exercise_id: int,
    use_case: ManageOwnExerciseImageUseCaseDep,
    current_user: CurrentUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    image = await use_case.patch_image(
        exercise_id=exercise_id, user_id=current_user.user_id, file=data.file, is_admin=current_user.is_admin
    )
    return ResponseSchema[FileUploadResponse](data=image)
