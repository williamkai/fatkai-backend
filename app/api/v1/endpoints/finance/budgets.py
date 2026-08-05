from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, FinanceBudgetServiceDep, FinanceBudgetWriteRateLimitDep
from app.api.v1.docs.finance import budgets as finance_doc
from app.features.finance.schemas.budget_schema import (
    BudgetCreate,
    BudgetRead,
    BudgetSummaryRead,
    BudgetSyncParams,
    BudgetSyncRead,
    BudgetUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[BudgetRead],
    summary=finance_doc.BUDGET_LIST_SUMMARY,
    description=finance_doc.BUDGET_LIST_DESC,
    responses=finance_doc.BUDGET_RESPONSES,
)
async def list_budgets(
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
    is_active: bool | None = Query(None, description="篩選啟用狀態 (true=啟用中 / false=停用)"),
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=50, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[BudgetRead]:
    result = await service.list_budgets(user_id=current_user.user_id, is_active=is_active, page=page, per_page=per_page)
    return PageResponseSchema[BudgetRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[BudgetRead],
    summary=finance_doc.BUDGET_CREATE_SUMMARY,
    description=finance_doc.BUDGET_CREATE_DESC,
    responses=finance_doc.BUDGET_WRITE_RESPONSES,
)
async def create_budget(
    data: BudgetCreate,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
    _: FinanceBudgetWriteRateLimitDep,
) -> ResponseSchema[BudgetRead]:
    result = await service.create_budget(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[BudgetRead](data=result)


@router.get(
    "/summaries",
    response_model=ResponseSchema[list[BudgetSummaryRead]],
    summary=finance_doc.BUDGET_SUMMARIES_SUMMARY,
    description=finance_doc.BUDGET_SUMMARIES_DESC,
    responses=finance_doc.BUDGET_RESPONSES,
)
async def list_active_summaries(
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[BudgetSummaryRead]]:
    result = await service.list_active_summaries(user_id=current_user.user_id)
    return ResponseSchema[list[BudgetSummaryRead]](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[BudgetSyncRead],
    summary=finance_doc.BUDGET_SYNC_SUMMARY,
    description=finance_doc.BUDGET_SYNC_DESC,
    responses=finance_doc.BUDGET_RESPONSES,
)
async def sync_budgets(
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
    params: BudgetSyncParams = Depends(),
) -> PageResponseSchema[BudgetSyncRead]:
    result = await service.sync_budgets(user_id=current_user.user_id, params=params)
    return PageResponseSchema[BudgetSyncRead](data=result)


@router.get(
    "/{budget_id}",
    response_model=ResponseSchema[BudgetRead],
    summary=finance_doc.BUDGET_GET_SUMMARY,
    description=finance_doc.BUDGET_GET_DESC,
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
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
    responses=finance_doc.BUDGET_WRITE_RESPONSES,
)
async def update_budget(
    budget_id: int,
    data: BudgetUpdate,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
    _: FinanceBudgetWriteRateLimitDep,
) -> ResponseSchema[BudgetRead]:
    result = await service.update_budget(user_id=current_user.user_id, budget_id=budget_id, obj_in=data)
    return ResponseSchema[BudgetRead](data=result)


@router.delete(
    "/{budget_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.BUDGET_DELETE_SUMMARY,
    description=finance_doc.BUDGET_DELETE_DESC,
    responses=finance_doc.BUDGET_ITEM_RESPONSES,
)
async def delete_budget(
    budget_id: int,
    service: FinanceBudgetServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_budget(user_id=current_user.user_id, budget_id=budget_id)
    return ResponseSchema[bool](data=result)
