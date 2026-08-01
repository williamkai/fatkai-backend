from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CurrentUser,
    GetWorkoutDashboardUseCaseDep,
    GetWorkoutFilterMetadataUseCaseDep,
    WorkoutServiceDep,
    WorkoutWriteRateLimitDep,
    require_module,
)
from app.api.v1.docs.fitness import workout as workout_doc
from app.features.fitness.schemas.workout_schema import (
    WorkoutAggregationParams,
    WorkoutDashboardResponse,
    WorkoutFilterMetadataParams,
    WorkoutFilterMetadataResponse,
    WorkoutSearchParams,
    WorkoutSessionCreate,
    WorkoutSessionRead,
    WorkoutSessionSyncRead,
    WorkoutSessionUpdate,
    WorkoutSyncParams,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.WORKOUT_LOG))])

# --- 訓練紀錄 ---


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
    params: WorkoutSearchParams = Depends(),
) -> PageResponseSchema[WorkoutSessionRead]:
    result = await service.search_sessions(user_id=current_user.user_id, params=params)
    return PageResponseSchema[WorkoutSessionRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[WorkoutSessionSyncRead],
    summary=workout_doc.SYNC_SUMMARY,
    description=workout_doc.SYNC_DESC,
    responses=workout_doc.SYNC_RESPONSES,
)
async def sync_sessions(
    service: WorkoutServiceDep,
    current_user: CurrentUser,
    params: WorkoutSyncParams = Depends(),
) -> PageResponseSchema[WorkoutSessionSyncRead]:
    result = await service.sync_sessions(user_id=current_user.user_id, params=params)
    return PageResponseSchema[WorkoutSessionSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.CREATE_SUMMARY,
    description=workout_doc.CREATE_DESC,
    responses=workout_doc.CREATE_RESPONSES,
)
async def create_session(
    data: WorkoutSessionCreate,
    service: WorkoutServiceDep,
    current_user: CurrentUser,
    _: WorkoutWriteRateLimitDep,
) -> ResponseSchema[WorkoutSessionRead]:
    result = await service.create_session(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[WorkoutSessionRead](data=result)


@router.get(
    "/{session_id}",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.GET_SUMMARY,
    description=workout_doc.GET_DESC,
    responses=workout_doc.GET_RESPONSES,
)
async def get_session(
    session_id: int, service: WorkoutServiceDep, current_user: CurrentUser
) -> ResponseSchema[WorkoutSessionRead]:
    session = await service.get_session(session_id=session_id, user_id=current_user.user_id)
    return ResponseSchema[WorkoutSessionRead](data=session)


@router.patch(
    "/{session_id}",
    response_model=ResponseSchema[WorkoutSessionRead],
    summary=workout_doc.UPDATE_SUMMARY,
    description=workout_doc.UPDATE_DESC,
    responses=workout_doc.UPDATE_RESPONSES,
)
async def update_session(
    session_id: int,
    data: WorkoutSessionUpdate,
    service: WorkoutServiceDep,
    current_user: CurrentUser,
    _: WorkoutWriteRateLimitDep,
) -> ResponseSchema[WorkoutSessionRead]:
    updated_session = await service.update_session(session_id=session_id, user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[WorkoutSessionRead](data=updated_session)


@router.delete(
    "/{session_id}",
    response_model=ResponseSchema[bool],
    summary=workout_doc.DELETE_SUMMARY,
    description=workout_doc.DELETE_DESC,
    responses=workout_doc.DELETE_RESPONSES,
)
async def delete_session(
    session_id: int, service: WorkoutServiceDep, current_user: CurrentUser
) -> ResponseSchema[bool]:
    result = await service.delete_session(session_id=session_id, user_id=current_user.user_id)
    return ResponseSchema[bool](data=result)


# --- 儀表板與中繼資料 ---


@router.get(
    "/filters/metadata",
    response_model=ResponseSchema[WorkoutFilterMetadataResponse],
    summary=workout_doc.FILTER_METADATA_SUMMARY,
    description=workout_doc.FILTER_METADATA_DESC,
    responses=workout_doc.FILTER_METADATA_RESPONSES,
)
async def get_filter_metadata(
    current_user: CurrentUser,
    use_case: GetWorkoutFilterMetadataUseCaseDep,
    params: WorkoutFilterMetadataParams = Depends(),
) -> ResponseSchema[WorkoutFilterMetadataResponse]:
    result = await use_case.execute(
        user_id=current_user.user_id,
        start_date=params.start_date,
        end_date=params.end_date,
    )
    return ResponseSchema[WorkoutFilterMetadataResponse](data=result)


@router.post(
    "/dashboard",
    response_model=ResponseSchema[WorkoutDashboardResponse],
    summary=workout_doc.DASHBOARD_SUMMARY,
    description=workout_doc.DASHBOARD_DESC,
    responses=workout_doc.DASHBOARD_RESPONSES,
)
async def get_workout_dashboard(
    current_user: CurrentUser,
    use_case: GetWorkoutDashboardUseCaseDep,
    params: WorkoutAggregationParams,
) -> ResponseSchema[WorkoutDashboardResponse]:
    result = await use_case.execute(
        user_id=current_user.user_id,
        params=params,
    )
    return ResponseSchema[WorkoutDashboardResponse](data=result)
