"""交易業務：記帳流水的建立/更新/刪除，並維護帳戶與綁定目標的快取欄位。

- finance_accounts.current_balance：依 transaction_type 加減帳戶餘額
- finance_goals：綁定帳戶餘額變動時同步目標進度與 status

與預算無直接耦合；預算摘要僅事後加總 expense。詳見 app/features/finance/。
"""

from datetime import datetime, time
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BusinessError,
    ConflictError,
    DatabaseError,
    FinanceAccountArchivedError,
    NotFoundError,
)
from app.database.postgres import safe_constraint_name
from app.features.finance.models import FinanceAccount, FinanceTransaction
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
    TransactionSyncParams,
    TransactionSyncRead,
    TransactionUpdate,
)
from app.features.finance.utils.budget_category import build_budget_category_rollup_ids
from app.features.finance.utils.linked_goal_sync import build_linked_goal_sync_update
from app.features.finance.utils.numeric import finance_amount_fits, normalize_finance_amount
from app.features.finance.utils.transaction import expected_category_type_for_transaction
from app.shared.base_schema import PageData
from app.shared.constants import FinanceAccountNature, FinanceGoalStatus, FinanceTransactionType
from app.utils.date_utils import TPE_TZ

_CLIENT_UUID_UNIQUE_INDEX = "ix_finance_transactions_client_uuid"
"""client_uuid 全表唯一索引名稱（見 migration cc66c1947bec）；用於跟分類 FK 違規區分成因。"""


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
        """建立交易並更新帳戶餘額 / 綁定目標進度（整個流程為一個原子操作）。"""
        tx = await self._create_transaction_uncommitted(user_id, obj_in)
        # 重送已刪除交易時回傳 tombstone（已預載關聯），不以 active-only 查詢重讀
        created = tx if tx.deleted_at is not None else await self._get_authorized_tx(user_id, tx.id)
        result = TransactionRead.model_validate(created)
        await self.session.commit()
        return result

    async def list_transactions(self, user_id: int, params: TransactionListParams) -> PageData[TransactionRead]:
        """分頁列出使用者交易，支援多條件篩選。"""
        # 以台北時區曆日邊界篩選，避免 naive datetime 被 asyncpg 視為 UTC
        start_dt = datetime.combine(params.start_date, time.min, tzinfo=TPE_TZ) if params.start_date else None
        end_dt = datetime.combine(params.end_date, time.max, tzinfo=TPE_TZ) if params.end_date else None

        category_ids: list[int] | None = None
        if params.category_id is not None and not params.include_child_categories:
            category_ids = [params.category_id]
        elif params.category_id is not None:
            # 父分類預設包含其子分類的交易，與預算的分類 rollup 一致
            child_ids_by_parent = await self.category_repo.list_direct_child_ids_by_parent_ids(
                user_id, [params.category_id]
            )
            category_ids = build_budget_category_rollup_ids(params.category_id, child_ids_by_parent)

        page_data = await self.transaction_repo.list_by_user(
            user_id=user_id,
            account_id=params.account_id,
            category_ids=category_ids,
            transaction_type=params.transaction_type,
            start_dt=start_dt,
            end_dt=end_dt,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data,
            [TransactionRead.model_validate(tx) for tx in page_data.items],
        )

    async def get_transaction(self, user_id: int, tx_id: int) -> TransactionRead:
        """取得單一交易詳細資訊。"""
        tx = await self._get_authorized_tx(user_id, tx_id)
        return TransactionRead.model_validate(tx)

    async def sync_transactions(self, user_id: int, params: TransactionSyncParams) -> PageData[TransactionSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動交易（含已刪除）。"""
        page_data_models = await self.transaction_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data_models,
            [TransactionSyncRead.model_validate(m) for m in page_data_models.items],
        )

    async def update_transaction(self, user_id: int, tx_id: int, obj_in: TransactionUpdate) -> TransactionRead:
        """更新交易可編輯欄位，同步修正帳戶餘額與綁定目標進度（原子操作）。

        account_id / transfer_account_id / transaction_type 不可修改。
        """
        tx = await self._get_authorized_tx_for_update(user_id, tx_id)
        locked_accounts = await self._lock_transaction_accounts(user_id, tx)
        update_data = obj_in.model_dump(exclude_unset=True)

        if "category_id" in update_data and update_data["category_id"] is not None:
            if tx.transaction_type == FinanceTransactionType.TRANSFER.value:
                raise BusinessError(message="transfer 交易不可指定 category_id")
            category = await self.category_repo.get_by_user_and_id_for_reference(user_id, update_data["category_id"])
            if not category:
                raise NotFoundError(message="找不到分類")
            self._assert_category_matches_transaction(tx.transaction_type, category.category_type)

        # 必須在 update 前算：update 會同步覆寫同一個 tx 物件的欄位
        reverse_deltas = self._stored_balance_deltas(tx, multiplier=-1, locked_accounts=locked_accounts)

        try:
            await self.transaction_repo.update(tx_id, update_data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError) and "category_id" in update_data:
                raise NotFoundError(message="找不到分類") from db_err
            raise

        tx_after = await self._get_authorized_tx(user_id, tx_id)
        # 回滾與重新套用合併成淨差額再檢查一次；分兩步各自檢查會把「中途」餘額當成最終結果，
        # 使已繳清的負債帳戶交易連改備註都被誤判欠款低於零
        apply_deltas = self._stored_balance_deltas(tx_after, multiplier=1, locked_accounts=locked_accounts)
        await self._apply_stored_deltas(self._merge_deltas(reverse_deltas, apply_deltas), locked_accounts)
        await self._sync_linked_goal_status(locked_accounts[tx_after.account_id])
        if tx_after.transfer_account_id is not None:
            await self._sync_linked_goal_status(locked_accounts[tx_after.transfer_account_id])

        updated = await self._get_authorized_tx_fresh(user_id, tx_id)
        result = TransactionRead.model_validate(updated)
        await self.session.commit()
        return result

    async def delete_transaction(self, user_id: int, tx_id: int) -> bool:
        """刪除交易並回滾帳戶餘額 / 綁定目標進度。"""
        tx = await self._get_authorized_tx_for_update(user_id, tx_id)
        locked_accounts = await self._lock_transaction_accounts(user_id, tx)

        await self._apply_balance(tx, multiplier=-1, locked_accounts=locked_accounts)
        await self._sync_linked_goal_status(locked_accounts[tx.account_id])
        if tx.transfer_account_id is not None:
            await self._sync_linked_goal_status(locked_accounts[tx.transfer_account_id])

        await self.transaction_repo.soft_delete(tx.id)
        await self.session.commit()
        return True

    async def _create_transaction_uncommitted(self, user_id: int, obj_in: TransactionCreate) -> FinanceTransaction:
        """建立交易並更新餘額／目標；僅 flush，不 commit。供多步驟 Use Case 組合。"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源，
        # 不重新鎖定帳戶、不重跑驗證、也絕對不能重複套用餘額異動——這是這五個 Finance 表裡
        # 冪等性最重要的一個，餘額變動不像其他表只是回傳既有資料，重複套用會直接算錯錢。
        existing = await self.transaction_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        locked_accounts = await self._validate_create(user_id, obj_in)

        data = obj_in.model_dump()
        data["user_id"] = user_id
        try:
            async with self.session.begin_nested():
                tx = await self.transaction_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是 client_uuid 被併發請求搶先建立，也可能是分類 FK 衝突。
                # 先以 client_uuid 回查，能找到就代表對方已經建立成功並套用餘額，直接回傳，不再重複套用。
                raced = await self.transaction_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
                # owner-scoped 查不到卻撞 client_uuid 唯一索引：UUID 已被其他使用者占用
                if safe_constraint_name(db_err.__cause__) == _CLIENT_UUID_UNIQUE_INDEX:
                    raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
                if obj_in.category_id is not None:
                    raise NotFoundError(message="找不到分類") from db_err
            raise

        await self._apply_balance(tx, multiplier=1, locked_accounts=locked_accounts)
        await self._sync_linked_goal_status(locked_accounts[tx.account_id])
        if tx.transfer_account_id is not None:
            await self._sync_linked_goal_status(locked_accounts[tx.transfer_account_id])

        return tx

    async def _validate_create(self, user_id: int, obj_in: TransactionCreate) -> dict[int, FinanceAccount]:
        """建立前鎖定完整Account graph，再鎖定分類、驗證歸屬、轉帳帳戶與分類。
        Account 一律先鎖、Category 後鎖——跟 `update_transaction`（先鎖 Account 再鎖 Category）
        維持同一個跨資源鎖定順序，避免兩條路徑對向鎖定造成死鎖（見 known-design §34）。"""
        if obj_in.transaction_type != FinanceTransactionType.TRANSFER.value and obj_in.transfer_account_id is not None:
            raise BusinessError(message="非 transfer 類型不可指定 transfer_account_id")

        account_ids = [obj_in.account_id]
        target_account_id: int | None = None
        if obj_in.transaction_type == FinanceTransactionType.TRANSFER.value:
            if obj_in.transfer_account_id is None:
                raise BusinessError(message="transfer 類型必須指定 transfer_account_id")
            if obj_in.transfer_account_id == obj_in.account_id:
                raise BusinessError(message="轉帳來源與目標帳戶不可相同")
            target_account_id = obj_in.transfer_account_id
            account_ids.append(target_account_id)

        locked = await self.account_repo.lock_accounts_for_update_ordered(user_id, account_ids)
        self._assert_complete_account_graph(account_ids, locked)
        account = locked[obj_in.account_id]

        if target_account_id is not None:
            to_account = locked[target_account_id]
            if account.currency != to_account.currency:
                raise BusinessError(message="轉帳來源與目標帳戶幣別須相同")

        category = None
        if obj_in.category_id is not None:
            category = await self.category_repo.get_by_user_and_id_for_reference(user_id, obj_in.category_id)
            if not category:
                raise NotFoundError(message="找不到分類")

        if obj_in.transaction_type in {
            FinanceTransactionType.INCOME.value,
            FinanceTransactionType.EXPENSE.value,
        }:
            if category is None:
                raise BusinessError(message=f"{obj_in.transaction_type} 類型必須指定 category_id")
            self._assert_category_matches_transaction(obj_in.transaction_type, category.category_type)
        return locked

    async def _apply_balance(
        self,
        tx: FinanceTransaction,
        multiplier: int,
        locked_accounts: dict[int, FinanceAccount],
    ) -> None:
        """依交易類型調整帳戶餘額（multiplier=1 為套用；-1 為回滾）。"""
        deltas = self._stored_balance_deltas(tx, multiplier=multiplier, locked_accounts=locked_accounts)
        await self._apply_stored_deltas(deltas, locked_accounts)

    async def _apply_stored_deltas(
        self,
        deltas: dict[int, Decimal],
        locked_accounts: dict[int, FinanceAccount],
    ) -> None:
        """先對所有參與帳戶完成範圍與負債下限預檢，全部通過才寫入（轉帳兩端不會只寫一半）。"""
        new_balances = {
            account_id: self._checked_stored_balance(locked_accounts[account_id], delta)
            for account_id, delta in deltas.items()
        }
        for account_id, new_balance in new_balances.items():
            await self.account_repo.update_instance(locked_accounts[account_id], {"current_balance": new_balance})

    @classmethod
    def _stored_balance_deltas(
        cls,
        tx: FinanceTransaction,
        multiplier: int,
        locked_accounts: dict[int, FinanceAccount],
    ) -> dict[int, Decimal]:
        """交易對各參與帳戶 stored current_balance 的增量。
        income／expense／transfer 是現金流方向，依 Account nature 反轉；adjustment 直接加減 stored 值。"""
        amount = tx.amount * multiplier
        tx_type = tx.transaction_type
        if tx_type == FinanceTransactionType.ADJUSTMENT_ADD.value:
            return {tx.account_id: amount}
        if tx_type == FinanceTransactionType.ADJUSTMENT_SUB.value:
            return {tx.account_id: -amount}

        cashflow: dict[int, Decimal] = {}
        if tx_type == FinanceTransactionType.INCOME.value:
            cashflow = {tx.account_id: amount}
        elif tx_type == FinanceTransactionType.EXPENSE.value:
            cashflow = {tx.account_id: -amount}
        elif tx_type == FinanceTransactionType.TRANSFER.value and tx.transfer_account_id is not None:
            cashflow = {tx.account_id: -amount, tx.transfer_account_id: amount}
        return {
            account_id: cls._cashflow_to_stored(locked_accounts[account_id], delta)
            for account_id, delta in cashflow.items()
        }

    @staticmethod
    def _cashflow_to_stored(account: FinanceAccount, delta: Decimal) -> Decimal:
        """現金流增量轉成 stored balance 增量：Liability 的 current_balance 是欠款，方向相反。"""
        return delta if account.account_nature == FinanceAccountNature.ASSET.value else -delta

    @staticmethod
    def _merge_deltas(*deltas: dict[int, Decimal]) -> dict[int, Decimal]:
        merged: dict[int, Decimal] = {}
        for delta_map in deltas:
            for account_id, delta in delta_map.items():
                merged[account_id] = merged.get(account_id, Decimal("0")) + delta
        return merged

    @staticmethod
    def _checked_stored_balance(account: FinanceAccount, delta: Decimal) -> Decimal:
        new_balance = normalize_finance_amount(account.current_balance + delta)
        if not finance_amount_fits(new_balance):
            raise BusinessError(message="此操作會使帳戶餘額超出可儲存範圍，請調整金額")
        if account.account_nature == FinanceAccountNature.LIABILITY.value and new_balance < Decimal("0"):
            raise BusinessError(message="此操作會使負債帳戶欠款低於零，請調整金額")
        return new_balance

    async def _sync_linked_goal_status(self, account: FinanceAccount) -> None:
        """交易寫入後，雙向同步連結此帳戶的目標狀態（ACTIVE↔COMPLETED）。

        account 須為呼叫端已鎖定並套用完餘額變動的同一 ORM 物件，避免重複查詢。
        """
        goals = await self.goal_repo.list_active_or_completed_linked_to_account_for_update(account.user_id, account.id)
        for goal in goals:
            sync_data = build_linked_goal_sync_update(
                current_balance=account.current_balance,
                target_amount=goal.target_amount,
                current_status=goal.status,
            )
            if (
                sync_data.get("status") == FinanceGoalStatus.ACTIVE.value
                and goal.status == FinanceGoalStatus.COMPLETED.value
                and await self.goal_repo.exists_active_for_linked_account(
                    account.user_id,
                    account.id,
                    exclude_goal_id=goal.id,
                )
            ):
                raise BusinessError(
                    message="此帳戶已有其他進行中目標，無法因餘額變動重新啟用已完成目標，請先封存其中一個目標"
                )
            try:
                await self.goal_repo.update_instance(goal, sync_data)
            except DatabaseError as db_err:
                if isinstance(db_err.__cause__, IntegrityError):
                    raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作") from db_err
                raise

    async def _get_authorized_tx(self, user_id: int, tx_id: int) -> FinanceTransaction:
        """取得交易並驗證所有權（IDOR 防護）。"""
        tx = await self.transaction_repo.get_by_user_and_id(user_id=user_id, tx_id=tx_id)
        if not tx:
            raise NotFoundError(message="找不到該交易記錄")
        return tx

    async def _get_authorized_tx_fresh(self, user_id: int, tx_id: int) -> FinanceTransaction:
        """PATCH後建立回應DTO前使用：強制覆蓋identity map，避免category等關聯殘留舊值。"""
        tx = await self.transaction_repo.get_by_user_and_id_fresh(user_id=user_id, tx_id=tx_id)
        if not tx:
            raise NotFoundError(message="找不到該交易記錄")
        return tx

    async def _get_authorized_tx_for_update(self, user_id: int, tx_id: int) -> FinanceTransaction:
        """取得owner-scoped active Transaction row lock。"""
        tx = await self.transaction_repo.get_by_user_and_id_for_update(user_id=user_id, tx_id=tx_id)
        if not tx:
            raise NotFoundError(message="找不到該交易記錄")
        return tx

    async def _lock_transaction_accounts(
        self,
        user_id: int,
        tx: FinanceTransaction,
    ) -> dict[int, FinanceAccount]:
        account_ids = self._transaction_account_ids(tx)
        locked = await self.account_repo.lock_accounts_for_update_ordered(user_id, account_ids)
        self._assert_complete_account_graph(account_ids, locked)
        return locked

    @staticmethod
    def _transaction_account_ids(tx: FinanceTransaction) -> list[int]:
        account_ids = [tx.account_id]
        if tx.transfer_account_id is not None:
            account_ids.append(tx.transfer_account_id)
        return account_ids

    @staticmethod
    def _assert_complete_account_graph(
        account_ids: list[int],
        locked: dict[int, FinanceAccount],
    ) -> None:
        if set(account_ids).difference(locked):
            raise FinanceAccountArchivedError()

    @staticmethod
    def _assert_category_matches_transaction(transaction_type: str, category_type: str) -> None:
        """income / expense 交易須綁定同 type 的分類。"""
        expected = expected_category_type_for_transaction(transaction_type)
        if expected is not None and category_type != expected:
            raise BusinessError(message=f"{transaction_type} 交易必須使用 {expected} 分類")
