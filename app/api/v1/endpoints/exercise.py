# app/api/v1/endpoints/exercise.py
from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, ExerciseServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import exercise_doc
from app.core.constants import ModuleCode
from app.schemas.exercise_schema import ExerciseCreate, ExerciseRead, ExerciseSearchParams, ExerciseUpdate
from app.schemas.response import PageResponseSchema, ResponseSchema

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
    result = await service.search_exercises(current_user, params)
    return ResponseSchema(data=result)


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
    new_exercise = await service.create_exercise(current_user, data)
    return ResponseSchema(data=new_exercise)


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
    exercise = await service.get_exercise_by_id(exercise_id, current_user)
    return ResponseSchema(data=exercise)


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
    updated_exercise = await service.update_exercise(exercise_id, current_user, data)
    return ResponseSchema(data=updated_exercise)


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
    result = await service.delete_exercise(exercise_id, current_user)
    return ResponseSchema(data=result)
