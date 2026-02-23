# app/api/v1/endpoints/diet_log.py
from datetime import date

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, DietLogServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import diet_log_doc
from app.schemas.diet_log_schema import DailySummary, DietLogCreate, DietLogRead, DietLogUpdate,DietLogBatchCreate
from app.schemas.response import PageResponseSchema, ResponseSchema

router = APIRouter(
    dependencies=[Depends(require_module("diet_log"))]
)


@router.get(
    "/",
    response_model=PageResponseSchema[DietLogRead],
    summary=diet_log_doc.SEARCH_SUMMARY,
    description=diet_log_doc.SEARCH_DESC,  # 👈 新增 description
    responses=diet_log_doc.SEARCH_RESPONSES,
)
async def search_logs(  # noqa: PLR0913
    service: DietLogServiceDep,
    current_user: CurrentUser,
    start_date: date = Query(..., description="開始日期 (YYYY-MM-DD)"),
    end_date: date = Query(..., description="結束日期 (YYYY-MM-DD)"),
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.diet_log_repo.search_by_date_range(current_user.id, start_date, end_date, page, size)
    return ResponseSchema(data=result)


@router.get(
    "/summary",
    response_model=ResponseSchema[DailySummary],
    summary=diet_log_doc.SUMMARY_SUMMARY,
    description=diet_log_doc.SUMMARY_DESC,
    responses=diet_log_doc.SUMMARY_RESPONSES,
)
async def get_daily_summary(
    service: DietLogServiceDep,
    current_user: CurrentUser,
    start_date: date = Query(..., description="開始日期 (YYYY-MM-DD)"),
    end_date: date = Query(..., description="結束日期 (YYYY-MM-DD)"),
):
    summary = await service.get_daily_summary(current_user.id, start_date, end_date)
    return ResponseSchema(data=summary)


@router.post(
    "/",
    response_model=ResponseSchema[DietLogRead],
    summary=diet_log_doc.CREATE_SUMMARY,
    description=diet_log_doc.CREATE_DESC,  # 👈 新增 description
    responses=diet_log_doc.CREATE_RESPONSES
)
async def create_log(data: DietLogCreate, service: DietLogServiceDep, current_user: CurrentUser):
    new_log = await service.create_log(current_user, data)
    return ResponseSchema(data=new_log)


@router.post(
    "/batch",
    response_model=ResponseSchema[list[DietLogRead]],
    summary=diet_log_doc.CREATE_BATCH_SUMMARY,
    description=diet_log_doc.CREATE_BATCH_DESC,
    responses=diet_log_doc.CREATE_BATCH_RESPONSES
)
async def create_logs_batch(
    data: DietLogBatchCreate,
    service: DietLogServiceDep,
    current_user: CurrentUser
):
    new_logs = await service.create_logs_batch(current_user, data.items)
    return ResponseSchema(data=new_logs)


@router.patch(
    "/{log_id}",
    response_model=ResponseSchema[DietLogRead],
    summary=diet_log_doc.UPDATE_SUMMARY,
    description=diet_log_doc.UPDATE_DESC,  # 👈 新增 description
    responses=diet_log_doc.UPDATE_RESPONSES
)
async def update_log(log_id: int, data: DietLogUpdate, service: DietLogServiceDep, current_user: CurrentUser):
    updated_log = await service.update_log(log_id, current_user, data)
    return ResponseSchema(data=updated_log)


@router.delete(
    "/{log_id}",
    response_model=ResponseSchema[bool],
    summary=diet_log_doc.DELETE_SUMMARY,
    description=diet_log_doc.DELETE_DESC,  # 👈 新增 description
    responses=diet_log_doc.DELETE_RESPONSES
)
async def delete_log(log_id: int, service: DietLogServiceDep, current_user: CurrentUser):
    result = await service.delete_log(log_id, current_user)
    return ResponseSchema(data=result)
