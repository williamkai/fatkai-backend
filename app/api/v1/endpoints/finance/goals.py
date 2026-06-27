from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser
from app.api.dependencies.providers.services import FinanceGoalServiceDep
from app.api.v1.docs.finance import goals as finance_doc
from app.features.finance.schemas.goal_schema import GoalCreate, GoalProgressUpdate, GoalRead, GoalUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[GoalRead],
    summary=finance_doc.GOAL_LIST_SUMMARY,
    description=finance_doc.GOAL_LIST_DESC,
    responses=finance_doc.GOAL_RESPONSES,
)
async def list_goals(
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
    status: str | None = Query(None, description="篩選狀態 (active / completed / archived)"),
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=50, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[GoalRead]:
    result = await service.list_goals(user_id=current_user.user_id, status=status, page=page, per_page=per_page)
    return PageResponseSchema[GoalRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[GoalRead],
    summary=finance_doc.GOAL_CREATE_SUMMARY,
    description=finance_doc.GOAL_CREATE_DESC,
    responses=finance_doc.GOAL_RESPONSES,
)
async def create_goal(
    data: GoalCreate,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GoalRead]:
    result = await service.create_goal(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[GoalRead](data=result)


@router.get(
    "/{goal_id}",
    response_model=ResponseSchema[GoalRead],
    summary=finance_doc.GOAL_GET_SUMMARY,
    description=finance_doc.GOAL_GET_DESC,
    responses=finance_doc.GOAL_ITEM_RESPONSES,
)
async def get_goal(
    goal_id: int,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GoalRead]:
    result = await service.get_goal(user_id=current_user.user_id, goal_id=goal_id)
    return ResponseSchema[GoalRead](data=result)


@router.patch(
    "/{goal_id}",
    response_model=ResponseSchema[GoalRead],
    summary=finance_doc.GOAL_UPDATE_SUMMARY,
    description=finance_doc.GOAL_UPDATE_DESC,
    responses=finance_doc.GOAL_ITEM_RESPONSES,
)
async def update_goal(
    goal_id: int,
    data: GoalUpdate,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GoalRead]:
    result = await service.update_goal(user_id=current_user.user_id, goal_id=goal_id, obj_in=data)
    return ResponseSchema[GoalRead](data=result)


@router.patch(
    "/{goal_id}/progress",
    response_model=ResponseSchema[GoalRead],
    summary=finance_doc.GOAL_PROGRESS_SUMMARY,
    description=finance_doc.GOAL_PROGRESS_DESC,
    responses=finance_doc.GOAL_ITEM_RESPONSES,
)
async def update_goal_progress(
    goal_id: int,
    data: GoalProgressUpdate,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GoalRead]:
    result = await service.update_goal_progress(
        user_id=current_user.user_id,
        goal_id=goal_id,
        current_amount=data.current_amount,
    )
    return ResponseSchema[GoalRead](data=result)


@router.delete(
    "/{goal_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.GOAL_DELETE_SUMMARY,
    description=finance_doc.GOAL_DELETE_DESC,
    responses=finance_doc.GOAL_ITEM_RESPONSES,
)
async def delete_goal(
    goal_id: int,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_goal(user_id=current_user.user_id, goal_id=goal_id)
    return ResponseSchema[bool](data=result)
