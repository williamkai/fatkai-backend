"""預算 API：/v1/finance/budgets。

薄封裝 FinanceBudgetService。/{budget_id}/summary 依滾動期加總 expense 交易，
不會在記帳時阻擋超支。
"""

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.services import FinanceBudgetServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.budget_schema import (
    BudgetCreate,
    BudgetRead,
    BudgetSummaryRead,
    BudgetUpdate,
)
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/",
    response_model=ResponseSchema[list[BudgetRead]],
    summary=finance_doc.BUDGET_LIST_SUMMARY,
    description=finance_doc.BUDGET_LIST_DESC,
    responses=finance_doc.BUDGET_RESPONSES,
    dependencies=_finance_module,
)
async def list_budgets(
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
    is_active: bool | None = Query(None, description="篩選啟用狀態 (true=啟用中 / false=停用)"),
) -> ResponseSchema[list[BudgetRead]]:
    result = await service.list_budgets(user_id=current_user.user_id, is_active=is_active)
    return ResponseSchema[list[BudgetRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[BudgetRead],
    summary=finance_doc.BUDGET_CREATE_SUMMARY,
    description=finance_doc.BUDGET_CREATE_DESC,
    responses=finance_doc.BUDGET_RESPONSES,
    dependencies=_finance_module,
)
async def create_budget(
    data: BudgetCreate,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[BudgetRead]:
    result = await service.create_budget(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[BudgetRead](data=result)


@router.get(
    "/{budget_id}",
    response_model=ResponseSchema[BudgetRead],
    summary="取得單一預算",
    description="透過 `budget_id` 取得預算詳細資訊（含分類明細）。",
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def get_budget(
    budget_id: int,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[BudgetRead]:
    result = await service.get_budget(user_id=current_user.user_id, budget_id=budget_id)
    return ResponseSchema[BudgetRead](data=result)


@router.get(
    "/{budget_id}/summary",
    response_model=ResponseSchema[BudgetSummaryRead],
    summary=finance_doc.BUDGET_SUMMARY_SUMMARY,
    description=finance_doc.BUDGET_SUMMARY_DESC,
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def get_budget_summary(
    budget_id: int,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[BudgetSummaryRead]:
    result = await service.get_budget_summary(user_id=current_user.user_id, budget_id=budget_id)
    return ResponseSchema[BudgetSummaryRead](data=result)


@router.patch(
    "/{budget_id}",
    response_model=ResponseSchema[BudgetRead],
    summary=finance_doc.BUDGET_UPDATE_SUMMARY,
    description=finance_doc.BUDGET_UPDATE_DESC,
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def update_budget(
    budget_id: int,
    data: BudgetUpdate,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[BudgetRead]:
    result = await service.update_budget(user_id=current_user.user_id, budget_id=budget_id, obj_in=data)
    return ResponseSchema[BudgetRead](data=result)


@router.delete(
    "/{budget_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.BUDGET_DELETE_SUMMARY,
    description=finance_doc.BUDGET_DELETE_DESC,
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def delete_budget(
    budget_id: int,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_budget(user_id=current_user.user_id, budget_id=budget_id)
    return ResponseSchema[bool](data=result)
