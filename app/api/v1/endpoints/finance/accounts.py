"""帳戶 API：/v1/finance/accounts。

薄封裝 FinanceAccountService；建立時設定 initial_balance 與 current_balance，
可一併寫入信用卡設定（account_type=credit_card 時）。
"""

from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.services import FinanceAccountServiceDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.account_schema import AccountCreate, AccountRead, AccountUpdate
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/",
    response_model=ResponseSchema[list[AccountRead]],
    summary=finance_doc.ACCOUNT_LIST_SUMMARY,
    description=finance_doc.ACCOUNT_LIST_DESC,
    responses=finance_doc.ACCOUNT_RESPONSES,
    dependencies=_finance_module,
)
async def list_accounts(
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[AccountRead]]:
    result = await service.list_accounts(user_id=current_user.user_id)
    return ResponseSchema[list[AccountRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[AccountRead],
    summary=finance_doc.ACCOUNT_CREATE_SUMMARY,
    description=finance_doc.ACCOUNT_CREATE_DESC,
    responses=finance_doc.ACCOUNT_RESPONSES,
    dependencies=_finance_module,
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
    dependencies=_finance_module,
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
    responses=finance_doc.ACCOUNT_ITEM_RESPONSES,
    dependencies=_finance_module,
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
    responses=finance_doc.ACCOUNT_ITEM_RESPONSES,
    dependencies=_finance_module,
)
async def delete_account(
    account_id: int,
    service: FinanceAccountServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_account(user_id=current_user.user_id, account_id=account_id)
    return ResponseSchema[bool](data=result)
