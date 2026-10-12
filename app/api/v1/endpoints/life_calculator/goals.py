from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, LifeGoalServiceDep
from app.api.v1.docs.life_calculator import goals as goals_doc
from app.features.life_calculator.schemas._types import LifeCalculatorRecordId
from app.features.life_calculator.schemas.life_goal_schema import (
    LifeGoalCreate,
    LifeGoalRead,
    LifeGoalSearchParams,
    LifeGoalSyncParams,
    LifeGoalSyncRead,
    LifeGoalUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[LifeGoalRead],
    summary=goals_doc.SEARCH_GOALS_SUMMARY,
    description=goals_doc.SEARCH_GOALS_DESC,
    responses=goals_doc.AUTH_RESPONSES,
)
async def search_goals(
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
    params: LifeGoalSearchParams = Depends(),
) -> PageResponseSchema[LifeGoalRead]:
    result = await service.search_goals(user_id=current_user.user_id, params=params)
    return PageResponseSchema[LifeGoalRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[LifeGoalSyncRead],
    summary=goals_doc.SYNC_GOALS_SUMMARY,
    description=goals_doc.SYNC_GOALS_DESC,
    responses=goals_doc.AUTH_RESPONSES,
)
async def sync_goals(
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
    params: LifeGoalSyncParams = Depends(),
) -> PageResponseSchema[LifeGoalSyncRead]:
    result = await service.sync_goals(user_id=current_user.user_id, params=params)
    return PageResponseSchema[LifeGoalSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[LifeGoalRead],
    summary=goals_doc.CREATE_GOAL_SUMMARY,
    description=goals_doc.CREATE_GOAL_DESC,
    responses=goals_doc.CREATE_GOAL_RESPONSES,
)
async def create_goal(
    data: LifeGoalCreate,
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeGoalRead]:
    result = await service.create_goal(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[LifeGoalRead](data=result)


@router.patch(
    "/{goal_id}",
    response_model=ResponseSchema[LifeGoalRead],
    summary=goals_doc.UPDATE_GOAL_SUMMARY,
    description=goals_doc.UPDATE_GOAL_DESC,
    responses=goals_doc.UPDATE_GOAL_RESPONSES,
)
async def update_goal(
    goal_id: LifeCalculatorRecordId,
    data: LifeGoalUpdate,
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeGoalRead]:
    result = await service.update_goal(goal_id=goal_id, current_user=current_user, obj_in=data)
    return ResponseSchema[LifeGoalRead](data=result)


@router.delete(
    "/{goal_id}",
    response_model=ResponseSchema[bool],
    summary=goals_doc.DELETE_GOAL_SUMMARY,
    description=goals_doc.DELETE_GOAL_DESC,
    responses=goals_doc.ITEM_RESPONSES,
)
async def delete_goal(
    goal_id: LifeCalculatorRecordId,
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_goal(goal_id=goal_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
