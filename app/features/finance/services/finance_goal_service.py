from typing import TypeVar

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceAccount, FinanceGoal
from app.features.finance.repositories import FinanceAccountRepository, FinanceGoalRepository
from app.features.finance.schemas.goal_schema import (
    GoalCreate,
    GoalRead,
    GoalSyncParams,
    GoalSyncRead,
    GoalUpdate,
)
from app.features.finance.utils.linked_goal_sync import build_linked_goal_sync_update
from app.shared.base_schema import PageData
from app.shared.constants import FinanceAccountNature, FinanceGoalStatus

_NON_ARCHIVED_GOAL_STATUSES = frozenset(
    {
        FinanceGoalStatus.ACTIVE.value,
        FinanceGoalStatus.COMPLETED.value,
    }
)

_GoalReadT = TypeVar("_GoalReadT", bound=GoalRead)


class FinanceGoalService:
    def __init__(
        self,
        session: AsyncSession,
        goal_repo: FinanceGoalRepository,
        account_repo: FinanceAccountRepository,
    ) -> None:
        self.session = session
        self.goal_repo = goal_repo
        self.account_repo = account_repo

    async def create_goal(self, user_id: int, obj_in: GoalCreate) -> GoalRead:
        """建立財務目標（必須綁定葉子帳戶）。"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在其餘驗證之前——否則同一筆重送可能被誤判成帳戶已有未封存目標等業務衝突。
        existing = await self.goal_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return await self._to_read(existing)

        linked_account = await self._assert_account_bindable_for_goal(user_id, obj_in.linked_account_id)
        # 已持有 Account row lock：同 key 的並行重送可能在等鎖期間由另一請求建立並 commit，
        # 須在「帳戶已有未封存目標」檢查前再查一次，否則會把重送誤判成 409。
        raced_before_insert = await self.goal_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if raced_before_insert:
            return await self._to_read(raced_before_insert)
        await self._assert_no_non_archived_goal_on_account(user_id, obj_in.linked_account_id)
        data = obj_in.model_dump()
        data["user_id"] = user_id
        data.update(
            build_linked_goal_sync_update(
                current_balance=linked_account.current_balance,
                target_amount=obj_in.target_amount,
                current_status=FinanceGoalStatus.ACTIVE.value,
            )
        )
        try:
            async with self.session.begin_nested():
                goal = await self.goal_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是 client_uuid 被併發請求搶先建立，也可能是帳戶已有未封存目標的唯一約束。
                raced = await self.goal_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return await self._to_read(raced)
                raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作") from db_err
            raise
        created = await self.goal_repo.get_by_user_and_id(user_id, goal.id)
        if not created:
            raise NotFoundError(message="找不到該財務目標")
        result = await self._to_read(created)
        await self.session.commit()
        return result

    async def list_goals(
        self, user_id: int, status: FinanceGoalStatus | None = None, page: int = 1, per_page: int = 50
    ) -> PageData[GoalRead]:
        """分頁列出使用者的財務目標（可依狀態篩選）。"""
        result = await self.goal_repo.paginate_by_user(user_id=user_id, status=status, page=page, per_page=per_page)
        items = [await self._to_read(g) for g in result.items]
        return PageData.from_pagination(result, items)

    async def get_goal(self, user_id: int, goal_id: int) -> GoalRead:
        """取得單一財務目標詳細資訊。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        return await self._to_read(goal)

    async def update_goal(self, user_id: int, goal_id: int, obj_in: GoalUpdate) -> GoalRead:
        """修改財務目標資訊（進度由綁定帳戶餘額決定）。"""
        goal, target_account = await self._lock_goal_update_context(user_id, goal_id, obj_in)
        if target_account is None:
            return await self._update_goal_on_closed_account(goal, obj_in)
        target_account_id = target_account.id
        # status／linked_account_id 的 explicit null 已被 schema 拒絕，None 即代表未送出
        target_status: str = obj_in.status if obj_in.status is not None else goal.status
        previous_status: str = goal.status
        changes_account = target_account_id != goal.linked_account_id
        occupies_account_slot = target_status in _NON_ARCHIVED_GOAL_STATUSES
        unarchives_goal = goal.status == FinanceGoalStatus.ARCHIVED.value and occupies_account_slot
        if changes_account or unarchives_goal:
            self._assert_account_nature_is_asset(target_account)
            await self._assert_account_is_leaf(user_id, target_account)
        if occupies_account_slot and (changes_account or unarchives_goal):
            await self._assert_no_non_archived_goal_on_account(
                user_id,
                target_account_id,
                exclude_goal_id=goal.id,
            )
        if update_data := obj_in.model_dump(exclude_unset=True):
            try:
                goal = await self.goal_repo.update_instance(goal, update_data)
            except DatabaseError as db_err:
                if isinstance(db_err.__cause__, IntegrityError):
                    raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作") from db_err
                raise
        # 已封存且維持封存（如改名／備註）不重抓餘額；首次封存會於此凍結當下餘額一次，解除封存則恢復即時同步。
        if not (previous_status == FinanceGoalStatus.ARCHIVED.value and target_status == previous_status):
            await self._persist_linked_goal_sync(goal, target_account)
        refreshed = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        if refreshed is None:
            raise NotFoundError(message="找不到該財務目標")
        result = await self._to_read(refreshed)
        await self.session.commit()
        return result

    async def delete_goal(self, user_id: int, goal_id: int) -> bool:
        """刪除財務目標（軟刪除）。"""
        goal = await self.goal_repo.get_by_user_and_id_for_update(user_id=user_id, goal_id=goal_id)
        if not goal:
            raise NotFoundError(message="找不到該財務目標")
        await self.goal_repo.soft_delete(goal.id)
        await self.session.commit()
        return True

    async def list_active_goals(self, user_id: int) -> list[GoalRead]:
        """Dashboard 用：取得所有進行中目標（無分頁限制，避免截斷）。"""
        goals = await self.goal_repo.list_active_by_user(user_id)
        return [await self._to_read(g) for g in goals]

    async def sync_goals(self, user_id: int, params: GoalSyncParams) -> PageData[GoalSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動目標（含已刪除），套用跟一般讀取端點一致的
        帳戶餘額覆蓋規則。"""
        page_data_models = await self.goal_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        items = [
            self._apply_linked_account_overrides(GoalSyncRead.model_validate(m), m) for m in page_data_models.items
        ]
        return PageData.from_pagination(page_data_models, items)

    async def _soft_delete_linked_goals_uncommitted(self, user_id: int, account_id: int) -> None:
        """連動軟刪綁定帳戶的未封存目標；僅 flush，不 commit。供封存帳戶 use case 組合。"""
        goals = await self.goal_repo.list_active_or_completed_linked_to_account_for_update(user_id, account_id)
        for goal in goals:
            await self.goal_repo.soft_delete(goal.id)

    async def _get_authorized_goal(self, user_id: int, goal_id: int) -> FinanceGoal:
        """取得目標並驗證所有權（IDOR 防護）。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id=user_id, goal_id=goal_id)
        if not goal:
            raise NotFoundError(message="找不到該財務目標")
        return goal

    async def _assert_account_bindable_for_goal(self, user_id: int, account_id: int) -> FinanceAccount:
        """驗證帳戶可作為財務目標綁定（葉子帳戶、未封存、非Liability）。"""
        account = await self.account_repo.get_by_user_and_id_for_update(user_id, account_id)
        if not account or account.deleted_at is not None:
            raise NotFoundError(message="找不到指定的綁定帳戶")
        self._assert_account_nature_is_asset(account)
        await self._assert_account_is_leaf(user_id, account)
        return account

    async def _assert_account_is_leaf(self, user_id: int, account: FinanceAccount) -> None:
        """對已鎖定Account重驗Leaf不變量。"""
        container_parent_ids = await self.account_repo.parent_ids_with_children(user_id)
        if account.id in container_parent_ids:
            raise BusinessError(message="有子帳的父帳容器不可綁定目標，請選擇葉子帳戶")

    @staticmethod
    def _assert_account_nature_is_asset(account: FinanceAccount) -> None:
        """Goal代表儲蓄／累積目標；Liability帳戶（信用卡／貸款）餘額代表負債，
        餘額上升代表負債增加而非進度，故不可綁定。"""
        if account.account_nature == FinanceAccountNature.LIABILITY.value:
            raise BusinessError(message="信用卡／貸款等負債帳戶不可綁定財務目標")

    async def _lock_goal_update_context(
        self,
        user_id: int,
        goal_id: int,
        obj_in: GoalUpdate,
    ) -> tuple[FinanceGoal, FinanceAccount | None]:
        """依Account→Goal順序取得fresh update context。

        已封存目標綁定的帳戶若已關閉（關帳只軟刪 active／completed 目標），回傳的帳戶為 None
        （僅在未同時改綁到存活帳戶時），由呼叫端只允許不涉及帳戶綁定的欄位。
        """
        candidate = await self._get_authorized_goal(user_id, goal_id)
        requested_id = obj_in.linked_account_id
        account_ids = [candidate.linked_account_id]
        if requested_id is not None:
            account_ids.append(requested_id)
        locked_accounts = await self.account_repo.lock_accounts_for_update_ordered(user_id, account_ids)
        goal = await self.goal_repo.get_by_user_and_id_for_update(user_id, goal_id)
        if goal is None:
            raise NotFoundError(message="找不到該財務目標")
        if goal.linked_account_id not in locked_accounts:
            if not self._is_archived_on_closed_account(goal, candidate):
                raise ConflictError(message="財務目標已被其他請求修改，請重試")
            if requested_id is None:
                return goal, None
        target_id = requested_id if requested_id is not None else goal.linked_account_id
        target_account = locked_accounts.get(target_id)
        if target_account is None:
            raise NotFoundError(message="找不到指定的綁定帳戶")
        return goal, target_account

    @staticmethod
    def _is_archived_on_closed_account(goal: FinanceGoal, candidate: FinanceGoal) -> bool:
        """鎖定前後綁定帳戶未變、狀態為封存，且原帳戶鎖不到（已關閉）。"""
        return goal.linked_account_id == candidate.linked_account_id and goal.status == FinanceGoalStatus.ARCHIVED.value

    async def _update_goal_on_closed_account(self, goal: FinanceGoal, obj_in: GoalUpdate) -> GoalRead:
        """綁定帳戶已關閉的封存目標：僅允許不涉及帳戶綁定的欄位；要恢復進行中須先改綁到存活帳戶。"""
        if obj_in.status is not None and obj_in.status != FinanceGoalStatus.ARCHIVED.value:
            raise ConflictError(message="綁定帳戶已關閉，請先將目標改綁至其他帳戶")
        if update_data := obj_in.model_dump(exclude_unset=True):
            await self.goal_repo.update_instance(goal, update_data)
        refreshed = await self.goal_repo.get_by_user_and_id(goal.user_id, goal.id)
        if refreshed is None:
            raise NotFoundError(message="找不到該財務目標")
        result = await self._to_read(refreshed)
        await self.session.commit()
        return result

    async def _assert_no_non_archived_goal_on_account(
        self,
        user_id: int,
        linked_account_id: int,
        *,
        exclude_goal_id: int | None = None,
    ) -> None:
        if await self.goal_repo.exists_non_archived_for_linked_account(
            user_id, linked_account_id, exclude_goal_id=exclude_goal_id
        ):
            raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作")

    async def _to_read(self, goal: FinanceGoal) -> GoalRead:
        """將 ORM 轉為 GoalRead，以綁定帳戶餘額覆蓋 current_amount 與 status。"""
        return self._apply_linked_account_overrides(GoalRead.model_validate(goal), goal)

    @staticmethod
    def _apply_linked_account_overrides(read: _GoalReadT, goal: FinanceGoal) -> _GoalReadT:
        """以綁定帳戶餘額覆蓋 current_amount 與 status；GoalRead／GoalSyncRead 共用同一套規則。
        已封存目標維持封存當下儲存的 current_amount 與 status，不隨帳戶餘額變動。"""
        acc = goal.linked_account
        if goal.status == FinanceGoalStatus.ARCHIVED.value:
            return read
        if acc and acc.deleted_at is None:
            current = acc.current_balance
            read = read.model_copy(update={"current_amount": current})
            if current >= read.target_amount and goal.status == FinanceGoalStatus.ACTIVE.value:
                read = read.model_copy(update={"status": FinanceGoalStatus.COMPLETED})
            elif current < read.target_amount and goal.status == FinanceGoalStatus.COMPLETED.value:
                read = read.model_copy(update={"status": FinanceGoalStatus.ACTIVE})
        return read

    async def _persist_linked_goal_sync(self, goal: FinanceGoal, account: FinanceAccount) -> None:
        """將綁定帳戶餘額與衍生 status 寫入 DB。"""
        if account.deleted_at is not None:
            raise BusinessError(message="綁定帳戶不存在或已封存")
        sync_data = build_linked_goal_sync_update(
            current_balance=account.current_balance,
            target_amount=goal.target_amount,
            current_status=goal.status,
        )
        await self.goal_repo.update(goal.id, sync_data)
