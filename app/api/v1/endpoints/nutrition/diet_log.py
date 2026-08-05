from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CurrentUser,
    DietLogBatchRateLimitDep,
    DietLogServiceDep,
    GetDailyDashboardUseCaseDep,
    require_module,
)
from app.api.v1.docs.nutrition import diet_log as diet_log_doc
from app.features.nutrition.schemas.diet_log_schema import (
    DailySummary,
    DietLogAnalyticsParams,
    DietLogAnalyticsResponse,
    DietLogBatchCreate,
    DietLogCreate,
    DietLogDashboardParams,
    DietLogRead,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogSyncParams,
    DietLogSyncRead,
    DietLogUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode
from app.use_cases.dashboard.schemas import DailyDietDashboard

# ─────────────────────────────────────────────────────────────────────────────
# 飲食紀錄 Router 分層
# ─────────────────────────────────────────────────────────────────────────────
router = APIRouter(dependencies=[Depends(require_module(ModuleCode.DIET_LOG))])


# --- 飲食紀錄 ---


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
    result = await service.search_logs(user_id=current_user.user_id, params=params)
    return PageResponseSchema[DietLogRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[DietLogSyncRead],
    summary=diet_log_doc.SYNC_SUMMARY,
    description=diet_log_doc.SYNC_DESC,
    responses=diet_log_doc.SYNC_RESPONSES,
)
async def sync_logs(
    service: DietLogServiceDep,
    current_user: CurrentUser,
    params: DietLogSyncParams = Depends(),
) -> PageResponseSchema[DietLogSyncRead]:
    result = await service.sync_logs(user_id=current_user.user_id, params=params)
    return PageResponseSchema[DietLogSyncRead](data=result)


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
    new_log = await service.create_log(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[DietLogRead](data=new_log)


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
    _: DietLogBatchRateLimitDep,
) -> ResponseSchema[list[DietLogRead]]:
    new_logs = await service.create_logs_batch(user_id=current_user.user_id, obj_in=data.items)
    return ResponseSchema[list[DietLogRead]](data=new_logs)


@router.patch(
    "/{log_id}",
    response_model=ResponseSchema[DietLogRead],
    summary=diet_log_doc.UPDATE_SUMMARY,
    description=diet_log_doc.UPDATE_DESC,
    responses=diet_log_doc.UPDATE_RESPONSES,
)
async def update_log(
    log_id: int,
    data: DietLogUpdate,
    service: DietLogServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[DietLogRead]:
    updated_log = await service.update_log(log_id=log_id, current_user=current_user, obj_in=data)
    return ResponseSchema[DietLogRead](data=updated_log)


@router.delete(
    "/{log_id}",
    response_model=ResponseSchema[bool],
    summary=diet_log_doc.DELETE_SUMMARY,
    description=diet_log_doc.DELETE_DESC,
    responses=diet_log_doc.DELETE_RESPONSES,
)
async def delete_log(log_id: int, service: DietLogServiceDep, current_user: CurrentUser) -> ResponseSchema[bool]:
    result = await service.delete_log(log_id=log_id, current_user=current_user)
    return ResponseSchema[bool](data=result)


# --- 摘要與分析 ---


@router.get(
    "/summary",
    response_model=PageResponseSchema[DailySummary],
    summary=diet_log_doc.SUMMARY_SUMMARY,
    description=diet_log_doc.SUMMARY_DESC,
    responses=diet_log_doc.SUMMARY_RESPONSES,
)
async def get_daily_summary(
    service: DietLogServiceDep,
    current_user: CurrentUser,
    params: DietLogSummaryParams = Depends(),
) -> PageResponseSchema[DailySummary]:
    summary = await service.get_daily_summary(user_id=current_user.user_id, params=params)
    return PageResponseSchema[DailySummary](data=summary)


@router.get(
    "/analytics",
    response_model=ResponseSchema[DietLogAnalyticsResponse],
    summary=diet_log_doc.ANALYTICS_SUMMARY,
    description=diet_log_doc.ANALYTICS_DESC,
    responses=diet_log_doc.ANALYTICS_RESPONSES,
)
async def get_diet_log_analytics(
    service: DietLogServiceDep,
    current_user: CurrentUser,
    params: DietLogAnalyticsParams = Depends(),
) -> ResponseSchema[DietLogAnalyticsResponse]:
    result = await service.get_diet_log_analytics(user_id=current_user.user_id, params=params)
    return ResponseSchema[DietLogAnalyticsResponse](data=result)


# --- 跨模組儀表板（health + nutrition）---


@router.get(
    "/dashboard",
    dependencies=[Depends(require_module(ModuleCode.BODY_METRIC))],
    response_model=ResponseSchema[DailyDietDashboard],
    summary=diet_log_doc.DASHBOARD_SUMMARY,
    description=diet_log_doc.DASHBOARD_DESC,
    responses=diet_log_doc.DASHBOARD_RESPONSES,
)
async def get_diet_dashboard(
    use_case: GetDailyDashboardUseCaseDep,
    current_user: CurrentUser,
    params: DietLogDashboardParams = Depends(),
) -> ResponseSchema[DailyDietDashboard]:
    dashboard_data = await use_case.execute(
        user_id=current_user.user_id,
        target_date=params.target_date,
    )
    return ResponseSchema[DailyDietDashboard](data=dashboard_data)
