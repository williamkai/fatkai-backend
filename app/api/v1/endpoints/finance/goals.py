"""財務目標 API：/v1/finance/goals。

薄封裝 FinanceGoalService。current_amount 由交易 Service 維護，此處僅 CRUD 目標設定。
"""

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.services import FinanceGoalServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/",
    response_model=ResponseSchema[list[GoalRead]],
    summary=finance_doc.GOAL_LIST_SUMMARY,
    description=finance_doc.GOAL_LIST_DESC,
    responses=finance_doc.GOAL_RESPONSES,
    dependencies=_finance_module,
)
async def list_goals(
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
    status: str | None = Query(None, description="篩選狀態 (active / completed / archived)"),
) -> ResponseSchema[list[GoalRead]]:
    result = await service.list_goals(user_id=current_user.user_id, status=status)
    return ResponseSchema[list[GoalRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[GoalRead],
    summary=finance_doc.GOAL_CREATE_SUMMARY,
    description=finance_doc.GOAL_CREATE_DESC,
    responses=finance_doc.GOAL_RESPONSES,
    dependencies=_finance_module,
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
    summary="取得單一財務目標",
    description="透過 `goal_id` 取得財務目標詳細資訊與達成進度。",
    responses=finance_doc.GOAL_ITEM_RESPONSES,
    dependencies=_finance_module,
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
    dependencies=_finance_module,
)
async def update_goal(
    goal_id: int,
    data: GoalUpdate,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GoalRead]:
    result = await service.update_goal(user_id=current_user.user_id, goal_id=goal_id, obj_in=data)
    return ResponseSchema[GoalRead](data=result)


@router.delete(
    "/{goal_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.GOAL_DELETE_SUMMARY,
    description=finance_doc.GOAL_DELETE_DESC,
    responses=finance_doc.GOAL_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def delete_goal(
    goal_id: int,
    service: FinanceGoalServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_goal(user_id=current_user.user_id, goal_id=goal_id)
    return ResponseSchema[bool](data=result)
