"""交易流水 API：/v1/finance/transactions。

薄封裝 FinanceTransactionService。建立/更新/刪除會同步維護
finance_accounts.current_balance 與可選的 finance_goals.current_amount。
業務規則詳見 FinanceTransactionService._apply_balance。
"""

from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.services import FinanceTransactionServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.transaction_schema import (
    TransactionCreate,
    TransactionListParams,
    TransactionRead,
    TransactionUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/",
    response_model=PageResponseSchema[TransactionRead],
    summary=finance_doc.TX_LIST_SUMMARY,
    description=finance_doc.TX_LIST_DESC,
    responses=finance_doc.TX_RESPONSES,
    dependencies=_finance_module,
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
    responses=finance_doc.TX_RESPONSES,
    dependencies=_finance_module,
)
async def create_transaction(
    data: TransactionCreate,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[TransactionRead]:
    result = await service.create_transaction(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[TransactionRead](data=result)


@router.get(
    "/{tx_id}",
    response_model=ResponseSchema[TransactionRead],
    summary=finance_doc.TX_GET_SUMMARY,
    description=finance_doc.TX_GET_DESC,
    responses=finance_doc.TX_ITEM_RESPONSES,
    dependencies=_finance_module,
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
    responses=finance_doc.TX_ITEM_RESPONSES,
    dependencies=_finance_module,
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
    responses=finance_doc.TX_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def delete_transaction(
    tx_id: int,
    service: FinanceTransactionServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_transaction(user_id=current_user.user_id, tx_id=tx_id)
    return ResponseSchema[bool](data=result)
