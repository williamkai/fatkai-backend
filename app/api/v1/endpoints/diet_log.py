# app/api/v1/endpoints/diet_log.py
from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, DietLogServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import diet_log_doc
from app.core.constants import ModuleCode
from app.schemas.diet_log_schema import (
    DailySummary,
    DietLogBatchCreate,
    DietLogCreate,
    DietLogRead,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogUpdate,
)
from app.schemas.response import PageResponseSchema, ResponseSchema

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.DIET_LOG))])


@router.get(
    "/",
    response_model=PageResponseSchema[DietLogRead],
    summary=diet_log_doc.SEARCH_SUMMARY,
    description=diet_log_doc.SEARCH_DESC,
    responses=diet_log_doc.SEARCH_RESPONSES,
)
async def search_logs(
    service: DietLogServiceDep,
    current_user: CurrentUser,
    params: DietLogSearchParams = Depends(),
) -> PageResponseSchema[DietLogRead]:
    result = await service.search_logs(current_user, params)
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
    params: DietLogSummaryParams = Depends(),
) -> ResponseSchema[DailySummary]:
    summary = await service.get_daily_summary(current_user.id, params)
    return ResponseSchema(data=summary)


@router.post(
    "/",
    response_model=ResponseSchema[DietLogRead],
    summary=diet_log_doc.CREATE_SUMMARY,
    description=diet_log_doc.CREATE_DESC,
    responses=diet_log_doc.CREATE_RESPONSES,
)
async def create_log(
    data: DietLogCreate,
    service: DietLogServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[DietLogRead]:
    new_log = await service.create_log(current_user, data)
    return ResponseSchema(data=new_log)


@router.post(
    "/batch",
    response_model=ResponseSchema[list[DietLogRead]],
    summary=diet_log_doc.CREATE_BATCH_SUMMARY,
    description=diet_log_doc.CREATE_BATCH_DESC,
    responses=diet_log_doc.CREATE_BATCH_RESPONSES,
)
async def create_logs_batch(
    data: DietLogBatchCreate,
    service: DietLogServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[DietLogRead]]:
    new_logs = await service.create_logs_batch(current_user, data.items)
    return ResponseSchema(data=new_logs)


@router.patch(
    "/{log_id}",
    response_model=ResponseSchema[DietLogRead],
    summary=diet_log_doc.UPDATE_SUMMARY,
    description=diet_log_doc.UPDATE_DESC,  # 👈 新增 description
    responses=diet_log_doc.UPDATE_RESPONSES,
)
async def update_log(
    log_id: int,
    data: DietLogUpdate,
    service: DietLogServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[DietLogRead]:
    updated_log = await service.update_log(log_id, current_user, data)
    return ResponseSchema(data=updated_log)


@router.delete(
    "/{log_id}",
    response_model=ResponseSchema[bool],
    summary=diet_log_doc.DELETE_SUMMARY,
    description=diet_log_doc.DELETE_DESC,
    responses=diet_log_doc.DELETE_RESPONSES,
)
async def delete_log(log_id: int, service: DietLogServiceDep, current_user: CurrentUser) -> ResponseSchema[bool]:
    result = await service.delete_log(log_id, current_user)
    return ResponseSchema(data=result)
