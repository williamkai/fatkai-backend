from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CurrentUser,
    TrainingContentQueryUseCaseDep,
    TrainingOverrideServiceDep,
    TrainingOverrideWriteUseCaseDep,
)
from app.api.v1.docs.coaching import overrides as override_doc
from app.api.v1.endpoints.coaching._guards import COACH_GUARD, COACH_WRITE_GUARD
from app.features.coaching.schemas.training_schema import (
    OverrideCreate,
    OverrideListParams,
    OverrideSummaryRead,
    OverrideUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.coaching.schemas import OverrideRead

# 教練端特別安排：建立與列表掛在 /coaching/relationships/{id}/overrides，單筆操作掛在 /coaching/overrides/{id}

relationship_router = APIRouter()
router = APIRouter()


@relationship_router.post(
    "/{relationship_id}/overrides",
    response_model=ResponseSchema[OverrideRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=override_doc.CREATE_SUMMARY,
    description=override_doc.CREATE_DESC,
    responses=override_doc.CREATE_RESPONSES,
)
async def create_override(
    relationship_id: int,
    data: OverrideCreate,
    use_case: TrainingOverrideWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[OverrideRead]:
    result = await use_case.create(current_user.user_id, relationship_id, data)
    return ResponseSchema[OverrideRead](data=result)


@relationship_router.get(
    "/{relationship_id}/overrides",
    response_model=PageResponseSchema[OverrideSummaryRead],
    dependencies=[COACH_GUARD],
    summary=override_doc.LIST_SUMMARY,
    description=override_doc.LIST_DESC,
    responses=override_doc.LIST_RESPONSES,
)
async def list_overrides(
    relationship_id: int,
    service: TrainingOverrideServiceDep,
    current_user: CurrentUser,
    params: OverrideListParams = Depends(),
) -> PageResponseSchema[OverrideSummaryRead]:
    result = await service.list_overrides(current_user.user_id, relationship_id, params)
    return PageResponseSchema[OverrideSummaryRead](data=result)


@router.get(
    "/{override_id}",
    response_model=ResponseSchema[OverrideRead],
    dependencies=[COACH_GUARD],
    summary=override_doc.GET_SUMMARY,
    description=override_doc.GET_DESC,
    responses=override_doc.GET_RESPONSES,
)
async def get_override(
    override_id: int,
    use_case: TrainingContentQueryUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[OverrideRead]:
    result = await use_case.get_override(current_user.user_id, override_id)
    return ResponseSchema[OverrideRead](data=result)


@router.patch(
    "/{override_id}",
    response_model=ResponseSchema[OverrideRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=override_doc.UPDATE_SUMMARY,
    description=override_doc.UPDATE_DESC,
    responses=override_doc.UPDATE_RESPONSES,
)
async def update_override(
    override_id: int,
    data: OverrideUpdate,
    use_case: TrainingOverrideWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[OverrideRead]:
    result = await use_case.update(current_user.user_id, override_id, data)
    return ResponseSchema[OverrideRead](data=result)


@router.delete(
    "/{override_id}",
    response_model=ResponseSchema[bool],
    dependencies=[COACH_GUARD],
    summary=override_doc.DELETE_SUMMARY,
    description=override_doc.DELETE_DESC,
    responses=override_doc.DELETE_RESPONSES,
)
async def delete_override(
    override_id: int,
    service: TrainingOverrideServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete(current_user.user_id, override_id)
    return ResponseSchema[bool](data=result)
