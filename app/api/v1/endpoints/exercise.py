# app/api/v1/endpoints/exercise.py
from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, ExerciseServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import exercise_doc
from app.schemas.exercise_schema import ExerciseCreate, ExerciseRead, ExerciseUpdate
from app.schemas.response import PageResponseSchema, ResponseSchema

# 🔥 統一掛上 "fitness" 模組的權限守門員
router = APIRouter(
    dependencies=[Depends(require_module("fitness"))]
)

@router.get(
    "/",
    response_model=PageResponseSchema[ExerciseRead],
    summary=exercise_doc.SEARCH_SUMMARY,
    description=exercise_doc.SEARCH_DESC,
    responses=exercise_doc.SEARCH_RESPONSES,
)
async def search_exercises(  # noqa: PLR0913
    service: ExerciseServiceDep,
    current_user: CurrentUser,
    keyword: str | None = Query(None, description="搜尋動作名稱或部位"),
    scope: str = Query("smart", description="搜尋範圍: smart, mine, all"),
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.search_exercises(current_user, keyword, scope, page, size)
    return ResponseSchema(data=result)

@router.post(
    "/",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.CREATE_SUMMARY,
    description=exercise_doc.CREATE_DESC,     # 👈 順便把我們剛寫好的 description 補上
    responses=exercise_doc.CREATE_RESPONSES,  # 👈 補上這行
)
async def create_exercise(data: ExerciseCreate, service: ExerciseServiceDep, current_user: CurrentUser):
    new_exercise = await service.create_exercise(current_user, data)
    return ResponseSchema(data=new_exercise)

@router.get(
    "/{exercise_id}",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.GET_SUMMARY,
    responses=exercise_doc.GET_RESPONSES
)
async def get_exercise(exercise_id: int, service: ExerciseServiceDep, current_user: CurrentUser):
    exercise = await service.get_exercise_by_id(exercise_id, current_user)
    return ResponseSchema(data=exercise)

@router.patch(
    "/{exercise_id}",
    response_model=ResponseSchema[ExerciseRead],
    summary=exercise_doc.UPDATE_SUMMARY,
    responses=exercise_doc.UPDATE_RESPONSES
)
async def update_exercise(
        exercise_id: int,
        data: ExerciseUpdate,
        service: ExerciseServiceDep,
        current_user: CurrentUser
):
    updated_exercise = await service.update_exercise(exercise_id, current_user, data)
    return ResponseSchema(data=updated_exercise)

@router.delete(
    "/{exercise_id}",
    response_model=ResponseSchema[bool],
    summary=exercise_doc.DELETE_SUMMARY,
    description=exercise_doc.DELETE_DESC,  # 👈 補上智慧刪除機制的說明
    responses=exercise_doc.DELETE_RESPONSES  # 👈 換成這個
)
async def delete_exercise(exercise_id: int, service: ExerciseServiceDep, current_user: CurrentUser):
    result = await service.delete_exercise(exercise_id, current_user)
    return ResponseSchema(data=result)
