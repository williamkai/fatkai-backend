"""財務目標 API：/v1/finance/goals。

薄封裝 FinanceGoalService。
- 無綁定帳戶的目標：透過 PATCH /{goal_id}/progress 手動更新進度（不影響帳戶餘額）
- 有綁定帳戶的目標：進度自動 = 帳戶餘額（每次讀取時即時反映）
"""

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.dependencies import CurrentUser
from app.api.dependencies.providers.services import FinanceGoalServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


class GoalProgressUpdate(BaseModel):
    current_amount: float = Field(..., ge=0, description="直接設定目前進度金額（僅適用於無綁定帳戶的目標）")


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
    summary="取得單一財務目標",
    description="透過 `goal_id` 取得財務目標詳細資訊與達成進度。",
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
    summary="手動更新目標進度",
    description=(
        "直接設定目標的 `current_amount`，不影響任何帳戶餘額。"
        "僅適用於**無綁定帳戶**的虛擬儲蓄目標（同帳戶預留款）。"
        "若目標已綁定帳戶，此端點會回傳錯誤。"
    ),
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
