# app/api/v1/endpoints/workout.py
from datetime import date
from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, WorkoutServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import workout_doc
from app.schemas.response import PageResponseSchema, ResponseSchema
from app.schemas.workout_schema import WorkoutSessionCreate, WorkoutSessionRead, WorkoutSessionUpdate

# 一樣掛在 fitness 模組下
router = APIRouter(
    dependencies=[Depends(require_module("fitness"))]
)

@router.get(
    "/",
    response_model=PageResponseSchema[WorkoutSessionRead],
    summary=workout_doc.SEARCH_SUMMARY,
    description=workout_doc.SEARCH_DESC,
    responses=workout_doc.SEARCH_RESPONSES,
)
async def search_sessions(
    service: WorkoutServiceDep,
    current_user: CurrentUser,
    start_date: date | None = Query(None, description="開始日期 (YYYY-MM-DD)，若未提供則不限制"),
    end_date: date | None = Query(None, description="結束日期 (YYYY-MM-DD)，若未提供則不限制"),
    keyword: str | None = Query(None, description="搜尋標題或筆記 (模糊搜尋)"),
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(40, ge=1, le=100, description="每頁幾筆訓練場次 (預設 40 場)"),  # 👈 對齊你的舊版設計
):
    result = await service.search_sessions(
        current_user, page, size, start_date, end_date, keyword
    )
    return ResponseSchema(data=result)

@router.post(
    "/",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.CREATE_SUMMARY,
    description=workout_doc.CREATE_DESC,
    responses=workout_doc.CREATE_RESPONSES
)
async def create_session(data: WorkoutSessionCreate, service: WorkoutServiceDep, current_user: CurrentUser):
    session = await service.create_session(current_user, data)
    return ResponseSchema(data=session)

@router.get(
    "/{session_id}",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.GET_SUMMARY,
    description=workout_doc.GET_DESC,
    responses=workout_doc.GET_RESPONSES
)
async def get_session(session_id: int, service: WorkoutServiceDep, current_user: CurrentUser):
    session = await service.get_session(session_id, current_user)
    return ResponseSchema(data=session)


@router.patch(
    "/{session_id}",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.UPDATE_SUMMARY,
    description=workout_doc.UPDATE_DESC,
    responses=workout_doc.UPDATE_RESPONSES
)
async def update_session(
    session_id: int,
    data: WorkoutSessionUpdate,
    service: WorkoutServiceDep,
    current_user: CurrentUser
):
    updated_session = await service.update_session(session_id, current_user, data)
    return ResponseSchema(data=updated_session)


@router.delete(
    "/{session_id}",
    response_model=ResponseSchema[bool],
    summary=workout_doc.DELETE_SUMMARY,
    description=workout_doc.DELETE_DESC,
    responses=workout_doc.DELETE_RESPONSES
)
async def delete_session(session_id: int, service: WorkoutServiceDep, current_user: CurrentUser):
    result = await service.delete_session(session_id, current_user)
    return ResponseSchema(data=result)
