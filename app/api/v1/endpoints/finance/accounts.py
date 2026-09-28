from fastapi import APIRouter, Depends, Query

from app.api.dependencies import (
    CloseFinanceAccountUseCaseDep,
    CurrentUser,
    FinanceAccountServiceDep,
    PartitionFinanceAccountUseCaseDep,
)
from app.api.v1.docs.finance import accounts as finance_doc
from app.features.finance.schemas.account_schema import (
    AccountClose,
    AccountCreate,
    AccountPartition,
    AccountRead,
    AccountSyncParams,
    AccountSyncRead,
    AccountUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_LIST_SUMMARY,
    description=finance_doc.ACCOUNT_LIST_DESC,
    responses=finance_doc.ACCOUNT_RESPONSES,
)
async def list_accounts(
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=20, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[AccountRead]:
    result = await service.list_accounts(user_id=current_user.user_id, page=page, per_page=per_page)
    return PageResponseSchema[AccountRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[AccountSyncRead],
    summary=finance_doc.ACCOUNT_SYNC_SUMMARY,
    description=finance_doc.ACCOUNT_SYNC_DESC,
    responses=finance_doc.ACCOUNT_SYNC_RESPONSES,
)
async def sync_accounts(
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
    params: AccountSyncParams = Depends(),
) -> PageResponseSchema[AccountSyncRead]:
    result = await service.sync_accounts(user_id=current_user.user_id, params=params)
    return PageResponseSchema[AccountSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_CREATE_SUMMARY,
    description=finance_doc.ACCOUNT_CREATE_DESC,
    responses=finance_doc.ACCOUNT_WRITE_RESPONSES,
)
async def create_account(
    data: AccountCreate,
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[AccountRead]:
    result = await service.create_account(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[AccountRead](data=result)


@router.get(
    "/{account_id}",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_GET_SUMMARY,
    description=finance_doc.ACCOUNT_GET_DESC,
    responses=finance_doc.ACCOUNT_ITEM_RESPONSES,
)
async def get_account(
    account_id: int,
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[AccountRead]:
    result = await service.get_account(user_id=current_user.user_id, account_id=account_id)
    return ResponseSchema[AccountRead](data=result)


@router.patch(
    "/{account_id}",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_UPDATE_SUMMARY,
    description=finance_doc.ACCOUNT_UPDATE_DESC,
    responses=finance_doc.ACCOUNT_WRITE_RESPONSES,
)
async def update_account(
    account_id: int,
    data: AccountUpdate,
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[AccountRead]:
    result = await service.update_account(user_id=current_user.user_id, account_id=account_id, obj_in=data)
    return ResponseSchema[AccountRead](data=result)


@router.delete(
    "/{account_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.ACCOUNT_DELETE_SUMMARY,
    description=finance_doc.ACCOUNT_DELETE_DESC,
    responses=finance_doc.ACCOUNT_WRITE_RESPONSES,
)
async def delete_account(
    account_id: int,
    use_case: CloseFinanceAccountUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await use_case.execute(
        user_id=current_user.user_id,
        account_id=account_id,
        obj_in=AccountClose(),
    )
    return ResponseSchema[bool](data=result)


@router.post(
    "/{account_id}/partition",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_PARTITION_SUMMARY,
    description=finance_doc.ACCOUNT_PARTITION_DESC,
    responses=finance_doc.ACCOUNT_WRITE_RESPONSES,
)
async def partition_account(
    account_id: int,
    data: AccountPartition,
    use_case: PartitionFinanceAccountUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[AccountRead]:
    result = await use_case.execute(
        user_id=current_user.user_id,
        parent_id=account_id,
        obj_in=data,
    )
    return ResponseSchema[AccountRead](data=result)


@router.post(
    "/{account_id}/close",
    response_model=ResponseSchema[bool],
    summary=finance_doc.ACCOUNT_CLOSE_SUMMARY,
    description=finance_doc.ACCOUNT_CLOSE_DESC,
    responses=finance_doc.ACCOUNT_WRITE_RESPONSES,
)
async def close_account(
    account_id: int,
    data: AccountClose,
    use_case: CloseFinanceAccountUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await use_case.execute(user_id=current_user.user_id, account_id=account_id, obj_in=data)
    return ResponseSchema[bool](data=result)


@router.post(
    "/{account_id}/reactivate",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_REACTIVATE_SUMMARY,
    description=finance_doc.ACCOUNT_REACTIVATE_DESC,
    responses=finance_doc.ACCOUNT_REACTIVATE_RESPONSES,
)
async def reactivate_account(
    account_id: int,
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[AccountRead]:
    result = await service.reactivate_account(user_id=current_user.user_id, account_id=account_id)
    return ResponseSchema[AccountRead](data=result)
