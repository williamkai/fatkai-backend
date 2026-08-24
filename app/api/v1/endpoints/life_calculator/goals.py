from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, LifeGoalServiceDep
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
    summary="搜尋人生目標",
    description="分頁列出目前使用者的人生目標，可依追蹤對象或狀態篩選。",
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
    summary="[PWA] 人生目標增量同步",
    description="依 updated_at 游標分頁查詢異動紀錄（含已刪除），供裝置本地鏡像追上伺服器狀態。",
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
    summary="新增人生目標",
    description="新增一個人生目標，可選擇綁定某個追蹤對象。",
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
    summary="修改人生目標",
    description="修改指定人生目標的標題、目標日期、狀態、備註或綁定對象。",
)
async def update_goal(
    goal_id: int,
    data: LifeGoalUpdate,
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LifeGoalRead]:
    result = await service.update_goal(goal_id=goal_id, current_user=current_user, obj_in=data)
    return ResponseSchema[LifeGoalRead](data=result)


@router.delete(
    "/{goal_id}",
    response_model=ResponseSchema[bool],
    summary="刪除人生目標",
    description="軟刪除指定人生目標。",
)
async def delete_goal(
    goal_id: int,
    service: LifeGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_goal(goal_id=goal_id, current_user=current_user)
    return ResponseSchema[bool](data=result)
