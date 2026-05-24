"""交易業務：記帳流水的建立/更新/刪除，並維護帳戶與目標的快取欄位。

- finance_accounts.current_balance：依 transaction_type 加減或覆寫（adjustment）
- finance_goals.current_amount：當交易帶 goal_id 時累加 amount

與預算無直接耦合；預算摘要僅事後加總 expense。詳見 docs/finance-module.md。
"""

from datetime import datetime, time

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.models import FinanceTransaction
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceCategoryRepository,
    FinanceGoalRepository,
    FinanceTransactionRepository,
)
from app.features.finance.schemas.transaction_schema import (
    TransactionCreate,
    TransactionListParams,
    TransactionRead,
    TransactionUpdate,
)
from app.shared.base_schema import PageData
from app.shared.constants import FinanceGoalStatus, FinanceTransactionType


class FinanceTransactionService:
    """記帳核心 Service；所有寫入路徑在同一 session 內 commit。"""

    def __init__(
        self,
        session: AsyncSession,
        transaction_repo: FinanceTransactionRepository,
        account_repo: FinanceAccountRepository,
        category_repo: FinanceCategoryRepository,
        goal_repo: FinanceGoalRepository,
    ) -> None:
        self.session = session
        self.transaction_repo = transaction_repo
        self.account_repo = account_repo
        self.category_repo = category_repo
        self.goal_repo = goal_repo

    async def create_transaction(self, user_id: int, obj_in: TransactionCreate) -> TransactionRead:
        """建立交易並更新帳戶餘額 / 目標進度（整個流程為一個原子操作）。"""
        await self._validate_create(user_id, obj_in)

        data = obj_in.model_dump()
        data["user_id"] = user_id
        tx = await self.transaction_repo.create(data)

        await self._apply_balance(user_id, tx, multiplier=1)

        if tx.goal_id is not None:
            await self._adjust_goal(user_id, tx.goal_id, float(tx.amount))

        await self.session.commit()
        await self.session.refresh(tx)
        return TransactionRead.model_validate(tx)

    async def list_transactions(self, user_id: int, params: TransactionListParams) -> PageData[TransactionRead]:
        """分頁列出使用者交易，支援多條件篩選。"""
        start_dt = datetime.combine(params.start_date, time.min) if params.start_date else None
        end_dt = datetime.combine(params.end_date, time.max) if params.end_date else None

        page_data = await self.transaction_repo.list_by_user(
            user_id=user_id,
            account_id=params.account_id,
            category_id=params.category_id,
            transaction_type=params.transaction_type,
            start_dt=start_dt,
            end_dt=end_dt,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData[TransactionRead](
            items=[TransactionRead.model_validate(tx) for tx in page_data.items],
            total=page_data.total,
            page=page_data.page,
            per_page=page_data.per_page,
            total_pages=page_data.total_pages,
        )

    async def get_transaction(self, user_id: int, tx_id: int) -> TransactionRead:
        """取得單一交易詳細資訊。"""
        tx = await self._get_authorized_tx(user_id, tx_id)
        return TransactionRead.model_validate(tx)

    async def update_transaction(self, user_id: int, tx_id: int, obj_in: TransactionUpdate) -> TransactionRead:
        """更新交易可編輯欄位，同步修正帳戶餘額與目標進度（原子操作）。

        account_id / transfer_account_id / transaction_type 不可修改。
        """
        tx = await self._get_authorized_tx(user_id, tx_id)
        update_data = obj_in.model_dump(exclude_unset=True)

        old_amount = float(tx.amount)
        old_goal_id = tx.goal_id
        new_amount = float(update_data.get("amount", tx.amount))
        new_goal_id = update_data.get("goal_id", tx.goal_id)

        tx_type = tx.transaction_type

        # 先回滾舊餘額影響（adjustment 類型直接設定餘額，無法回滾，跳過）
        if tx_type != FinanceTransactionType.ADJUSTMENT.value:
            await self._apply_balance(user_id, tx, multiplier=-1)

        await self.transaction_repo.update(tx_id, update_data)

        # 套用新餘額影響
        if tx_type != FinanceTransactionType.ADJUSTMENT.value:
            tx_after = await self._get_authorized_tx(user_id, tx_id)
            await self._apply_balance(user_id, tx_after, multiplier=1)
        else:
            # adjustment：直接將帳戶餘額設為新金額
            account = await self.account_repo.get_by_user_and_id(user_id, tx.account_id)
            if account:
                await self.account_repo.update_instance(account, {"current_balance": new_amount})

        # 同步目標進度
        if old_goal_id != new_goal_id:
            if old_goal_id is not None:
                await self._adjust_goal(user_id, old_goal_id, -old_amount)
            if new_goal_id is not None:
                await self._adjust_goal(user_id, new_goal_id, new_amount)
        elif old_goal_id is not None and old_amount != new_amount:
            await self._adjust_goal(user_id, old_goal_id, new_amount - old_amount)

        await self.session.commit()
        updated = await self._get_authorized_tx(user_id, tx_id)
        return TransactionRead.model_validate(updated)

    async def delete_transaction(self, user_id: int, tx_id: int) -> bool:
        """刪除交易並回滾帳戶餘額 / 目標進度（adjustment 類型餘額不做回滾）。"""
        tx = await self._get_authorized_tx(user_id, tx_id)

        if tx.transaction_type != FinanceTransactionType.ADJUSTMENT.value:
            await self._apply_balance(user_id, tx, multiplier=-1)

        if tx.goal_id is not None:
            await self._adjust_goal(user_id, tx.goal_id, -float(tx.amount))

        await self.transaction_repo.delete(tx.id)
        await self.session.commit()
        return True

    # ── 內部輔助 ──────────────────────────────────────────────────────────────

    async def _validate_create(self, user_id: int, obj_in: TransactionCreate) -> None:
        """建立前驗證：帳戶歸屬、轉帳帳戶、分類等。"""
        account = await self.account_repo.get_by_user_and_id(user_id, obj_in.account_id)
        if not account:
            raise NotFoundError(message="找不到帳戶")

        if obj_in.transaction_type == FinanceTransactionType.TRANSFER.value:
            if obj_in.transfer_account_id is None:
                raise BusinessError(message="transfer 類型必須指定 transfer_account_id")
            if obj_in.transfer_account_id == obj_in.account_id:
                raise BusinessError(message="轉帳來源與目標帳戶不可相同")
            to_account = await self.account_repo.get_by_user_and_id(user_id, obj_in.transfer_account_id)
            if not to_account:
                raise NotFoundError(message="找不到轉帳目標帳戶")

        if obj_in.transaction_type in {
            FinanceTransactionType.INCOME.value,
            FinanceTransactionType.EXPENSE.value,
        }:
            if obj_in.category_id is None:
                raise BusinessError(message=f"{obj_in.transaction_type} 類型必須指定 category_id")
            category = await self.category_repo.get_by_user_and_id(user_id, obj_in.category_id)
            if not category:
                raise NotFoundError(message="找不到分類")

        if obj_in.goal_id is not None:
            goal = await self.goal_repo.get_by_user_and_id(user_id, obj_in.goal_id)
            if not goal:
                raise NotFoundError(message="找不到財務目標")

    async def _apply_balance(self, user_id: int, tx: FinanceTransaction, multiplier: int) -> None:
        """依交易類型調整帳戶餘額（multiplier=1 為套用；-1 為回滾）。

        類型與帳戶影響（amount 恆為正數）：
          income     → 主帳戶 +amount * multiplier
          expense    → 主帳戶 -amount * multiplier
          transfer   → 主帳戶 -amount；transfer_account +amount（各乘 multiplier）
          adjustment → multiplier=1 時將主帳戶餘額「設為」amount（非加減）；回滾時不處理
        """
        tx_type = tx.transaction_type
        amount = float(tx.amount) * multiplier

        if tx_type == FinanceTransactionType.INCOME.value:
            await self._delta_balance(user_id, tx.account_id, amount)

        elif tx_type == FinanceTransactionType.EXPENSE.value:
            await self._delta_balance(user_id, tx.account_id, -amount)

        elif tx_type == FinanceTransactionType.TRANSFER.value:
            await self._delta_balance(user_id, tx.account_id, -amount)
            if tx.transfer_account_id is not None:
                await self._delta_balance(user_id, tx.transfer_account_id, amount)

        elif tx_type == FinanceTransactionType.ADJUSTMENT.value and multiplier == 1:
            # 調整類型：直接設定餘額為指定金額（乘法不適用）
            account = await self.account_repo.get_by_user_and_id(user_id, tx.account_id)
            if account:
                await self.account_repo.update_instance(account, {"current_balance": float(tx.amount)})

    async def _delta_balance(self, user_id: int, account_id: int, delta: float) -> None:
        """以增量方式更新帳戶 current_balance（flush 但不 commit）。"""
        account = await self.account_repo.get_by_user_and_id(user_id, account_id)
        if account:
            new_balance = float(account.current_balance) + delta
            await self.account_repo.update_instance(account, {"current_balance": new_balance})

    async def _adjust_goal(self, user_id: int, goal_id: int, delta: float) -> None:
        """調整財務目標的 current_amount；達成時自動更新 status。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        if not goal:
            return

        new_amount = max(float(goal.current_amount) + delta, 0.0)
        update_data: dict = {"current_amount": new_amount}

        if new_amount >= float(goal.target_amount) and goal.status == FinanceGoalStatus.ACTIVE.value:
            update_data["status"] = FinanceGoalStatus.COMPLETED.value

        await self.goal_repo.update_instance(goal, update_data)

    async def _get_authorized_tx(self, user_id: int, tx_id: int) -> FinanceTransaction:
        """取得交易並驗證所有權（IDOR 防護）。"""
        tx = await self.transaction_repo.get_by_user_and_id(user_id=user_id, tx_id=tx_id)
        if not tx:
            raise NotFoundError(message="找不到該交易記錄")
        return tx
