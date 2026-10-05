from fastapi import APIRouter, Depends

from app.api.dependencies import (
    BodyMetricServiceDep,
    BodyMetricUseCaseDep,
    CurrentUser,
    GetWeightTrendUseCaseDep,
    require_module,
)
from app.api.v1.docs.health import body_metric as body_metric_doc
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricRead,
    BodyMetricSearchParams,
    BodyMetricSyncParams,
    BodyMetricSyncRead,
    BodyMetricUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode
from app.use_cases.health.schemas import WeightTrendParams, WeightTrendResponse

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.BODY_METRIC))])


@router.get(
    "/",
    response_model=PageResponseSchema[BodyMetricRead],
    summary=body_metric_doc.SEARCH_SUMMARY,
    description=body_metric_doc.SEARCH_DESC,
    responses=body_metric_doc.SEARCH_RESPONSES,
)
async def search_logs(
    service: BodyMetricServiceDep,
    current_user: CurrentUser,
    params: BodyMetricSearchParams = Depends(),
) -> PageResponseSchema[BodyMetricRead]:
    result = await service.search_logs(user_id=current_user.user_id, params=params)
    return PageResponseSchema[BodyMetricRead](data=result)


@router.get(
    "/latest",
    response_model=ResponseSchema[BodyMetricRead],
    summary=body_metric_doc.GET_LATEST_SUMMARY,
    description=body_metric_doc.GET_LATEST_DESC,
    responses=body_metric_doc.GET_LATEST_RESPONSES,
)
async def get_latest_log(
    service: BodyMetricServiceDep,
    current_user: CurrentUser,
    params: BodyMetricLatestParams = Depends(),
) -> ResponseSchema[BodyMetricRead]:
    result = await service.get_latest_log(user_id=current_user.user_id, params=params)
    return ResponseSchema[BodyMetricRead](data=result)


@router.get(
    "/trend",
    response_model=ResponseSchema[WeightTrendResponse],
    summary=body_metric_doc.TREND_SUMMARY,
    description=body_metric_doc.TREND_DESC,
    responses=body_metric_doc.TREND_RESPONSES,
)
async def get_weight_trend(
    use_case: GetWeightTrendUseCaseDep,
    current_user: CurrentUser,
    params: WeightTrendParams = Depends(),
) -> ResponseSchema[WeightTrendResponse]:
    result = await use_case.execute(user_id=current_user.user_id, params=params)
    return ResponseSchema[WeightTrendResponse](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[BodyMetricSyncRead],
    summary=body_metric_doc.SYNC_SUMMARY,
    description=body_metric_doc.SYNC_DESC,
    responses=body_metric_doc.SYNC_RESPONSES,
)
async def sync_logs(
    service: BodyMetricServiceDep,
    current_user: CurrentUser,
    params: BodyMetricSyncParams = Depends(),
) -> PageResponseSchema[BodyMetricSyncRead]:
    result = await service.sync_logs(user_id=current_user.user_id, params=params)
    return PageResponseSchema[BodyMetricSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[BodyMetricRead],
    summary=body_metric_doc.CREATE_SUMMARY,
    description=body_metric_doc.CREATE_DESC,
    responses=body_metric_doc.CREATE_RESPONSES,
)
async def create_log(
    data: BodyMetricCreate,
    use_case: BodyMetricUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[BodyMetricRead]:
    new_log = await use_case.create_log(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[BodyMetricRead](data=new_log)


@router.patch(
    "/{log_id}",
    response_model=ResponseSchema[BodyMetricRead],
    summary=body_metric_doc.UPDATE_SUMMARY,
    description=body_metric_doc.UPDATE_DESC,
    responses=body_metric_doc.UPDATE_RESPONSES,
)
async def update_log(
    log_id: int,
    data: BodyMetricUpdate,
    use_case: BodyMetricUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[BodyMetricRead]:
    updated_log = await use_case.update_log(log_id=log_id, current_user=current_user, obj_in=data)
    return ResponseSchema[BodyMetricRead](data=updated_log)


@router.delete(
    "/{log_id}",
    response_model=ResponseSchema[bool],
    summary=body_metric_doc.DELETE_SUMMARY,
    description=body_metric_doc.DELETE_DESC,
    responses=body_metric_doc.DELETE_RESPONSES,
)
async def delete_log(
    log_id: int,
    service: BodyMetricServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_log(log_id=log_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
