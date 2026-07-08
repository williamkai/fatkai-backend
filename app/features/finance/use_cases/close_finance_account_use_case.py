from datetime import datetime
from decimal import Decimal

from app.core.exceptions import BusinessError
from app.features.finance.schemas.account_schema import AccountClose
from app.features.finance.schemas.transaction_schema import TransactionCreate
from app.features.finance.services import FinanceAccountService, FinanceTransactionService
from app.shared.constants import FinanceTransactionType


class CloseFinanceAccountUseCase:
    """封存帳戶用例：子帳餘額自動回母；頂層可選轉入後封存。"""

    def __init__(
        self,
        account_service: FinanceAccountService,
        transaction_service: FinanceTransactionService,
    ) -> None:
        self.account_service = account_service
        self.transaction_service = transaction_service

    async def execute(self, user_id: int, account_id: int, obj_in: AccountClose) -> bool:
        account = await self.account_service.get_account(user_id=user_id, account_id=account_id)
        balance = Decimal(str(account.current_balance))
        transfer_to = obj_in.transfer_to_account_id

        if account.parent_id is not None:
            await self._transfer_child_balance_if_needed(
                user_id=user_id,
                account_id=account_id,
                parent_id=account.parent_id,
                balance=balance,
                transfer_to=transfer_to,
            )
        elif transfer_to is not None and balance > 0:
            if transfer_to == account_id:
                raise BusinessError(message="轉入帳戶不可與封存帳戶相同")
            await self._transfer_balance(
                user_id=user_id,
                from_account_id=account_id,
                to_account_id=transfer_to,
                amount=balance,
            )

        return await self.account_service.delete_account(user_id=user_id, account_id=account_id)

    async def _transfer_child_balance_if_needed(
        self,
        *,
        user_id: int,
        account_id: int,
        parent_id: int,
        balance: Decimal,
        transfer_to: int | None,
    ) -> None:
        if transfer_to is not None and transfer_to != parent_id:
            raise BusinessError(message="子帳戶封存時餘額僅能轉回母帳戶")
        if balance <= 0:
            return
        await self._transfer_balance(
            user_id=user_id,
            from_account_id=account_id,
            to_account_id=parent_id,
            amount=balance,
        )

    async def _transfer_balance(
        self,
        *,
        user_id: int,
        from_account_id: int,
        to_account_id: int,
        amount: Decimal,
    ) -> None:
        await self.transaction_service.create_transaction(
            user_id=user_id,
            obj_in=TransactionCreate(
                account_id=from_account_id,
                transfer_account_id=to_account_id,
                transaction_type=FinanceTransactionType.TRANSFER.value,
                amount=amount,
                transaction_at=datetime.now().astimezone(),
            ),
        )
