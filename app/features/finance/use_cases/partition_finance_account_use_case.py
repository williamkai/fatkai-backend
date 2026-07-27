from decimal import Decimal
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.schemas.account_schema import (
    AccountCreate,
    AccountCurrencyValue,
    AccountPartition,
    AccountRead,
)
from app.features.finance.schemas.transaction_schema import TransactionCreate
from app.features.finance.services import FinanceAccountService, FinanceTransactionService
from app.shared.constants import FinanceAccountNature, FinanceAccountType, FinanceTransactionType
from app.utils.date_utils import now_utc


class PartitionFinanceAccountUseCase:
    """分割子帳用例：建立空子帳 + 可選撥款，全請求僅一次 commit。"""

    def __init__(
        self,
        session: AsyncSession,
        account_service: FinanceAccountService,
        transaction_service: FinanceTransactionService,
    ) -> None:
        self.session = session
        self.account_service = account_service
        self.transaction_service = transaction_service

    async def execute(self, user_id: int, parent_id: int, obj_in: AccountPartition) -> AccountRead:
        parent = await self.account_service._validate_parent_for_child_create(user_id, parent_id)

        allocate = obj_in.allocate_amount
        if allocate is not None and allocate > 0 and allocate > parent.current_balance:
            raise BusinessError(message="撥款金額不可超過父帳目前餘額")

        child = await self.account_service._create_account_uncommitted(
            user_id,
            AccountCreate(
                name=obj_in.name,
                account_type=FinanceAccountType(parent.account_type),
                account_nature=FinanceAccountNature(parent.account_nature),
                currency=cast(AccountCurrencyValue, parent.currency),
                initial_balance=Decimal("0"),
                parent_id=parent_id,
                note=obj_in.note,
                credit_card_settings=None,
            ),
        )

        if allocate is not None and allocate > 0:
            await self.transaction_service._create_transaction_uncommitted(
                user_id=user_id,
                obj_in=TransactionCreate(
                    account_id=parent_id,
                    category_id=None,
                    transfer_account_id=child.id,
                    transaction_type=FinanceTransactionType.TRANSFER,
                    amount=allocate,
                    transaction_at=now_utc(),
                    merchant=None,
                    description=None,
                    note=None,
                ),
            )

        refreshed = await self.account_service.account_repo.get_by_user_and_id(user_id, child.id)
        if not refreshed:
            raise NotFoundError(message="找不到該帳戶")
        result = await self.account_service._to_read(user_id, refreshed)
        await self.session.commit()
        return result
