"""交易業務：記帳流水的建立/更新/刪除，並維護帳戶與目標的快取欄位。

- finance_accounts.current_balance：依 transaction_type 加減帳戶餘額
- finance_goals.current_amount：當交易帶 goal_id 時累加 amount

與預算無直接耦合；預算摘要僅事後加總 expense。詳見 app/features/finance/。
"""

from datetime import datetime, time
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.models import FinanceGoal, FinanceTransaction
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
from app.features.finance.utils.linked_goal_sync import build_linked_goal_sync_update
from app.features.finance.utils.transaction import expected_category_type_for_transaction
from app.shared.base_schema import PageData
from app.shared.constants import FinanceAccountNature, FinanceTransactionType
from app.utils.date_utils import TPE_TZ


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
        await self._sync_linked_goal_status(user_id, tx.account_id)
        if tx.transfer_account_id is not None:
            await self._sync_linked_goal_status(user_id, tx.transfer_account_id)

        if tx.goal_id is not None:
            await self._adjust_goal(user_id, tx.goal_id, tx.amount)

        await self.session.commit()
        created = await self._get_authorized_tx(user_id, tx.id)
        return TransactionRead.model_validate(created)

    async def list_transactions(self, user_id: int, params: TransactionListParams) -> PageData[TransactionRead]:
        """分頁列出使用者交易，支援多條件篩選。"""
        # 以台北時區曆日邊界篩選，避免 naive datetime 被 asyncpg 視為 UTC
        start_dt = datetime.combine(params.start_date, time.min, tzinfo=TPE_TZ) if params.start_date else None
        end_dt = datetime.combine(params.end_date, time.max, tzinfo=TPE_TZ) if params.end_date else None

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

        # IDOR 防護：驗證 category_id / goal_id 歸屬（與 _validate_create 對稱）
        if "category_id" in update_data and update_data["category_id"] is not None:
            category = await self.category_repo.get_by_user_and_id(user_id, update_data["category_id"])
            if not category:
                raise NotFoundError(message="找不到分類")
            self._assert_category_matches_transaction(tx.transaction_type, category.category_type)
        if "goal_id" in update_data and update_data["goal_id"] is not None:
            goal = await self.goal_repo.get_by_user_and_id(user_id, update_data["goal_id"])
            if not goal:
                raise NotFoundError(message="找不到財務目標")
            self._assert_goal_taggable(goal)

        old_amount = tx.amount
        old_goal_id = tx.goal_id
        new_amount = update_data.get("amount", tx.amount)
        new_goal_id = update_data.get("goal_id", tx.goal_id)

        # 先回滾舊餘額影響
        await self._apply_balance(user_id, tx, multiplier=-1)

        await self.transaction_repo.update(tx_id, update_data)

        # 套用新餘額影響
        tx_after = await self._get_authorized_tx(user_id, tx_id)
        await self._apply_balance(user_id, tx_after, multiplier=1)
        await self._sync_linked_goal_status(user_id, tx_after.account_id)
        if tx_after.transfer_account_id is not None:
            await self._sync_linked_goal_status(user_id, tx_after.transfer_account_id)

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
        """刪除交易並回滾帳戶餘額 / 目標進度。"""
        tx = await self._get_authorized_tx(user_id, tx_id)

        await self._apply_balance(user_id, tx, multiplier=-1)
        await self._sync_linked_goal_status(user_id, tx.account_id)
        if tx.transfer_account_id is not None:
            await self._sync_linked_goal_status(user_id, tx.transfer_account_id)

        if tx.goal_id is not None:
            await self._adjust_goal(user_id, tx.goal_id, -tx.amount)

        await self.transaction_repo.soft_delete(tx.id)
        await self.session.commit()
        return True

    # ── 內部輔助 ──────────────────────────────────────────────────────────────

    async def _validate_create(self, user_id: int, obj_in: TransactionCreate) -> None:
        """建立前驗證：帳戶歸屬、轉帳帳戶、分類等。"""
        account = await self.account_repo.get_by_user_and_id(user_id, obj_in.account_id)
        if not account:
            raise NotFoundError(message="找不到帳戶")

        if obj_in.transaction_type != FinanceTransactionType.TRANSFER.value and obj_in.transfer_account_id is not None:
            raise BusinessError(message="非 transfer 類型不可指定 transfer_account_id")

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
            self._assert_category_matches_transaction(obj_in.transaction_type, category.category_type)

        if obj_in.goal_id is not None:
            goal = await self.goal_repo.get_by_user_and_id(user_id, obj_in.goal_id)
            if not goal:
                raise NotFoundError(message="找不到財務目標")
            self._assert_goal_taggable(goal)

    async def _apply_balance(self, user_id: int, tx: FinanceTransaction, multiplier: int) -> None:
        """依交易類型調整帳戶餘額（multiplier=1 為套用；-1 為回滾）。

        類型與資產帳戶影響（amount 恆為正數；負債帳戶於 _delta_balance 反轉符號）：
          income         → 主帳戶 +amount * multiplier
          expense        → 主帳戶 -amount * multiplier
          transfer       → 主帳戶 -amount；transfer_account +amount（各乘 multiplier）
          adjustment_add → 主帳戶 +amount * multiplier
          adjustment_sub → 主帳戶 -amount * multiplier
        """
        tx_type = tx.transaction_type
        amount = tx.amount * multiplier

        if tx_type == FinanceTransactionType.INCOME.value:
            await self._delta_balance(user_id, tx.account_id, amount)

        elif tx_type == FinanceTransactionType.EXPENSE.value:
            await self._delta_balance(user_id, tx.account_id, -amount)

        elif tx_type == FinanceTransactionType.TRANSFER.value:
            await self._delta_balance(user_id, tx.account_id, -amount)
            if tx.transfer_account_id is not None:
                await self._delta_balance(user_id, tx.transfer_account_id, amount)

        elif tx_type == FinanceTransactionType.ADJUSTMENT_ADD.value:
            await self._delta_balance(user_id, tx.account_id, amount)

        elif tx_type == FinanceTransactionType.ADJUSTMENT_SUB.value:
            await self._delta_balance(user_id, tx.account_id, -amount)

    async def _delta_balance(self, user_id: int, account_id: int, delta: Decimal) -> None:
        """以增量方式更新帳戶 current_balance（SELECT FOR UPDATE 防並發競態，flush 但不 commit）。

        資產帳戶：delta 直接加總（餘額 = 擁有多少錢）。
        負債帳戶：反轉 delta（餘額 = 欠款正數；expense 的 -delta → 欠款增加）。
        """
        account = await self.account_repo.get_by_user_and_id_for_update(user_id, account_id)
        if account:
            effective_delta = delta if account.account_nature == FinanceAccountNature.ASSET.value else -delta
            new_balance = account.current_balance + effective_delta
            if account.account_nature == FinanceAccountNature.LIABILITY.value and new_balance < Decimal("0"):
                raise BusinessError(message="此操作會使負債帳戶欠款低於零，請調整金額")
            await self.account_repo.update_instance(account, {"current_balance": new_balance})

    async def _adjust_goal(self, user_id: int, goal_id: int, delta: Decimal) -> None:
        """調整財務目標的 current_amount；依進度雙向更新 status（與 linked goal 語意一致）。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        if not goal or goal.linked_account_id is not None:
            return

        new_amount = max(goal.current_amount + delta, Decimal("0"))
        sync_data = build_linked_goal_sync_update(
            current_balance=new_amount,
            target_amount=goal.target_amount,
            current_status=goal.status,
        )
        await self.goal_repo.update_instance(goal, sync_data)

    async def _sync_linked_goal_status(self, user_id: int, account_id: int) -> None:
        """交易寫入後，雙向同步連結此帳戶的目標狀態（ACTIVE↔COMPLETED）。

        帳戶餘額可能上升（create/update）或下降（delete）；
        一律重新對照 target_amount 決定最終 status，不假設方向。
        """
        account = await self.account_repo.get_by_user_and_id(user_id, account_id)
        if not account:
            return
        goals = await self.goal_repo.list_active_or_completed_linked_to_account(user_id, account_id)
        for goal in goals:
            sync_data = build_linked_goal_sync_update(
                current_balance=account.current_balance,
                target_amount=goal.target_amount,
                current_status=goal.status,
            )
            await self.goal_repo.update_instance(goal, sync_data)

    async def _get_authorized_tx(self, user_id: int, tx_id: int) -> FinanceTransaction:
        """取得交易並驗證所有權（IDOR 防護）。"""
        tx = await self.transaction_repo.get_by_user_and_id(user_id=user_id, tx_id=tx_id)
        if not tx:
            raise NotFoundError(message="找不到該交易記錄")
        return tx

    @staticmethod
    def _assert_category_matches_transaction(transaction_type: str, category_type: str) -> None:
        """income / expense 交易須綁定同 type 的分類。"""
        expected = expected_category_type_for_transaction(transaction_type)
        if expected is not None and category_type != expected:
            raise BusinessError(message=f"{transaction_type} 交易必須使用 {expected} 分類")

    @staticmethod
    def _assert_goal_taggable(goal: FinanceGoal) -> None:
        """已綁定帳戶的目標進度由餘額決定，不可再由交易 goal_id 標記。"""
        if goal.linked_account_id is not None:
            raise BusinessError(message="已綁定帳戶的目標不可由交易標記，進度由帳戶餘額自動決定")
