from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, FinanceTransactionServiceDep
from app.api.v1.docs.finance import transactions as finance_doc
from app.features.finance.schemas.transaction_schema import (
    TransactionCreate,
    TransactionListParams,
    TransactionRead,
    TransactionSyncParams,
    TransactionSyncRead,
    TransactionUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[TransactionRead],
    summary=finance_doc.TX_LIST_SUMMARY,
    description=finance_doc.TX_LIST_DESC,
    responses=finance_doc.TX_RESPONSES,
)
async def list_transactions(
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
    params: TransactionListParams = Depends(),
) -> PageResponseSchema[TransactionRead]:
    result = await service.list_transactions(user_id=current_user.user_id, params=params)
    return PageResponseSchema[TransactionRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[TransactionRead],
    summary=finance_doc.TX_CREATE_SUMMARY,
    description=finance_doc.TX_CREATE_DESC,
    responses=finance_doc.TX_WRITE_RESPONSES,
)
async def create_transaction(
    data: TransactionCreate,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[TransactionRead]:
    result = await service.create_transaction(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[TransactionRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[TransactionSyncRead],
    summary=finance_doc.TX_SYNC_SUMMARY,
    description=finance_doc.TX_SYNC_DESC,
    responses=finance_doc.TX_RESPONSES,
)
async def sync_transactions(
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
    params: TransactionSyncParams = Depends(),
) -> PageResponseSchema[TransactionSyncRead]:
    result = await service.sync_transactions(user_id=current_user.user_id, params=params)
    return PageResponseSchema[TransactionSyncRead](data=result)


@router.get(
    "/{tx_id}",
    response_model=ResponseSchema[TransactionRead],
    summary=finance_doc.TX_GET_SUMMARY,
    description=finance_doc.TX_GET_DESC,
    responses=finance_doc.TX_ITEM_RESPONSES,
)
async def get_transaction(
    tx_id: int,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[TransactionRead]:
    result = await service.get_transaction(user_id=current_user.user_id, tx_id=tx_id)
    return ResponseSchema[TransactionRead](data=result)


@router.patch(
    "/{tx_id}",
    response_model=ResponseSchema[TransactionRead],
    summary=finance_doc.TX_UPDATE_SUMMARY,
    description=finance_doc.TX_UPDATE_DESC,
    responses=finance_doc.TX_WRITE_RESPONSES,
)
async def update_transaction(
    tx_id: int,
    data: TransactionUpdate,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[TransactionRead]:
    result = await service.update_transaction(user_id=current_user.user_id, tx_id=tx_id, obj_in=data)
    return ResponseSchema[TransactionRead](data=result)


@router.delete(
    "/{tx_id}",
    response_model=ResponseSchema[bool],
    summary=finance_doc.TX_DELETE_SUMMARY,
    description=finance_doc.TX_DELETE_DESC,
    responses=finance_doc.TX_WRITE_RESPONSES,
)
async def delete_transaction(
    tx_id: int,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_transaction(user_id=current_user.user_id, tx_id=tx_id)
    return ResponseSchema[bool](data=result)
