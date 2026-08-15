from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError
from app.features.finance.models.finance_account import FinanceAccount
from app.features.finance.schemas.account_schema import AccountClose
from app.features.finance.schemas.transaction_schema import TransactionCreate
from app.features.finance.services import FinanceAccountService, FinanceGoalService, FinanceTransactionService
from app.shared.constants import FinanceAccountNature, FinanceTransactionType
from app.utils.date_utils import now_utc


class CloseFinanceAccountUseCase:
    """封存帳戶用例：子帳餘額自動回母；頂層資產可轉出後封存、負債可合併至其他負債後封存。"""

    def __init__(
        self,
        session: AsyncSession,
        account_service: FinanceAccountService,
        transaction_service: FinanceTransactionService,
        goal_service: FinanceGoalService,
    ) -> None:
        self.session = session
        self.account_service = account_service
        self.transaction_service = transaction_service
        self.goal_service = goal_service

    async def execute(self, user_id: int, account_id: int, obj_in: AccountClose) -> bool:
        transfer_to = obj_in.transfer_to_account_id
        candidate = await self.account_service._get_authorized_account(user_id, account_id)
        related_account_ids = [value for value in (candidate.parent_id, transfer_to) if value is not None]
        account = await self.account_service._assert_account_closeable(
            user_id,
            account_id,
            related_account_ids=related_account_ids,
        )
        balance = Decimal(str(account.current_balance))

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
            await self._transfer_balance_on_close(
                user_id=user_id,
                closing_account=account,
                transfer_to_id=transfer_to,
                amount=balance,
            )

        await self.goal_service._soft_delete_linked_goals_uncommitted(user_id, account_id)
        await self.account_service._soft_delete_account_uncommitted(account_id)
        await self.session.commit()
        return True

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
        if balance == 0:
            return
        if balance > 0:
            await self._transfer_balance(
                user_id=user_id,
                from_account_id=account_id,
                to_account_id=parent_id,
                amount=balance,
            )
            return
        # 子帳戶為負餘額（透支）：母帳戶反向撥款吸收虧空，維持「Partitioning 是內部
        # Transfer、family total 不變」的不變量，而不是任由虧空隨軟刪除消失。
        await self._transfer_balance(
            user_id=user_id,
            from_account_id=parent_id,
            to_account_id=account_id,
            amount=-balance,
        )

    async def _transfer_balance_on_close(
        self,
        *,
        user_id: int,
        closing_account: FinanceAccount,
        transfer_to_id: int,
        amount: Decimal,
    ) -> None:
        """頂層封存前轉帳：資產從待封存流出；負債合併時目標負債為來源、待封存為目的。"""
        target = await self.account_service._get_authorized_account(user_id, transfer_to_id)
        if closing_account.account_nature == FinanceAccountNature.LIABILITY.value:
            if target.account_nature != FinanceAccountNature.LIABILITY.value:
                raise BusinessError(
                    message="負債帳戶封存時僅能合併至其他負債帳戶；繳清欠款請先建立轉帳（付款帳戶 → 此帳戶）",
                )
            await self._transfer_balance(
                user_id=user_id,
                from_account_id=transfer_to_id,
                to_account_id=closing_account.id,
                amount=amount,
            )
            return
        await self._transfer_balance(
            user_id=user_id,
            from_account_id=closing_account.id,
            to_account_id=transfer_to_id,
            amount=amount,
        )

    async def _transfer_balance(
        self,
        *,
        user_id: int,
        from_account_id: int,
        to_account_id: int,
        amount: Decimal,
    ) -> None:
        await self.transaction_service._create_transaction_uncommitted(
            user_id=user_id,
            obj_in=TransactionCreate(
                account_id=from_account_id,
                category_id=None,
                transfer_account_id=to_account_id,
                transaction_type=FinanceTransactionType.TRANSFER,
                amount=amount,
                transaction_at=now_utc(),
                merchant=None,
                description=None,
                note=None,
            ),
        )
