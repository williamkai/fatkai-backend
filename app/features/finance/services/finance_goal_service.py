from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.linked_goal_sync import build_linked_goal_sync_update
from app.features.finance.models import FinanceAccount, FinanceGoal
from app.features.finance.repositories import FinanceAccountRepository, FinanceGoalRepository
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate
from app.shared.base_schema import PageData
from app.shared.constants import FinanceGoalStatus
from app.shared.numeric import decimal_round, to_decimal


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
        """建立財務目標。"""
        linked_account: FinanceAccount | None = None
        if obj_in.linked_account_id is not None:
            linked_account = await self.account_repo.get_by_user_and_id(user_id, obj_in.linked_account_id)
            if not linked_account:
                raise NotFoundError(message="找不到指定的綁定帳戶")
        data = obj_in.model_dump()
        data["user_id"] = user_id
        if linked_account is not None:
            data.update(
                build_linked_goal_sync_update(
                    current_balance=linked_account.current_balance,
                    target_amount=obj_in.target_amount,
                    current_status=FinanceGoalStatus.ACTIVE.value,
                )
            )
        else:
            data["current_amount"] = 0
        goal = await self.goal_repo.create(data)
        await self.session.commit()
        created = await self.goal_repo.get_by_user_and_id(user_id, goal.id)
        if not created:
            raise NotFoundError(message="找不到該財務目標")
        return await self._to_read(user_id, created)

    async def list_goals(
        self, user_id: int, status: str | None = None, page: int = 1, per_page: int = 50
    ) -> PageData[GoalRead]:
        """分頁列出使用者的財務目標（可依狀態篩選）。"""
        result = await self.goal_repo.paginate_by_user(user_id=user_id, status=status, page=page, per_page=per_page)
        items = [await self._to_read(user_id, g) for g in result.items]
        return PageData[GoalRead](
            items=items,
            total=result.total,
            page=result.page,
            per_page=result.per_page,
            total_pages=result.total_pages,
        )

    async def get_goal(self, user_id: int, goal_id: int) -> GoalRead:
        """取得單一財務目標詳細資訊。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        return await self._to_read(user_id, goal)

    async def update_goal(self, user_id: int, goal_id: int, obj_in: GoalUpdate) -> GoalRead:
        """修改財務目標資訊（current_amount 不可手動修改，由交易自動維護）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        if obj_in.linked_account_id is not None:
            acc = await self.account_repo.get_by_user_and_id(user_id, obj_in.linked_account_id)
            if not acc:
                raise NotFoundError(message="找不到指定的綁定帳戶")
        update_data = obj_in.model_dump(exclude_unset=True)
        if update_data:
            await self.goal_repo.update(goal.id, update_data)
        updated = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        if updated is None:
            raise NotFoundError(message="找不到該財務目標")
        await self._persist_linked_goal_sync(user_id, updated)
        await self.session.commit()
        refreshed = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        return await self._to_read(user_id, refreshed)  # type: ignore[arg-type]

    async def delete_goal(self, user_id: int, goal_id: int) -> bool:
        """刪除財務目標（軟刪除；已關聯的交易不受影響，goal_id 欄位保留）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        await self.goal_repo.soft_delete(goal.id)
        await self.session.commit()
        return True

    async def update_goal_progress(self, user_id: int, goal_id: int, current_amount: Decimal) -> GoalRead:
        """手動設定目標進度（僅限無綁定帳戶的虛擬目標，不影響帳戶餘額）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        if goal.linked_account_id is not None:
            raise BusinessError(message="已綁定帳戶的目標進度由帳戶餘額自動決定，無需手動更新")
        rounded = decimal_round(to_decimal(current_amount), 2)
        update_data: dict[str, Decimal | str] = {"current_amount": rounded}
        if rounded >= goal.target_amount and goal.status == FinanceGoalStatus.ACTIVE.value:
            update_data["status"] = FinanceGoalStatus.COMPLETED.value
        await self.goal_repo.update(goal.id, update_data)
        await self.session.commit()
        updated = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        return await self._to_read(user_id, updated)  # type: ignore[arg-type]

    async def list_active_goals(self, user_id: int) -> list[GoalRead]:
        """Dashboard 用：取得所有進行中目標（無分頁限制，避免截斷）。"""
        goals = await self.goal_repo.list_active_by_user(user_id)
        return [await self._to_read(user_id, g) for g in goals]

    # ── 內部輔助 ─────────────────────────────────────────────────────────────

    async def _get_authorized_goal(self, user_id: int, goal_id: int) -> FinanceGoal:
        """取得目標並驗證所有權（IDOR 防護）。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id=user_id, goal_id=goal_id)
        if not goal:
            raise NotFoundError(message="找不到該財務目標")
        return goal

    async def _to_read(self, user_id: int, goal: FinanceGoal) -> GoalRead:
        """將 ORM 轉為 GoalRead，若有綁定帳戶則以帳戶餘額覆蓋 current_amount。

        使用 repo `_read_opts` 預載的 linked_account，不再發額外 SELECT。
        status 雙向同步：ACTIVE→COMPLETED（達標）；COMPLETED→ACTIVE（餘額跌破目標）。
        DB 寫入由 create/update 與交易路徑負責；此處 overlay 確保回傳與預載帳戶餘額一致。
        """
        read = GoalRead.model_validate(goal)
        if goal.linked_account_id is not None:
            acc = goal.linked_account  # 由 _read_opts 預載 linked_account
            if acc and acc.deleted_at is None:
                current = Decimal(str(acc.current_balance))
                read = read.model_copy(update={"current_amount": current})
                if current >= read.target_amount and goal.status == FinanceGoalStatus.ACTIVE.value:
                    read = read.model_copy(update={"status": FinanceGoalStatus.COMPLETED.value})
                elif current < read.target_amount and goal.status == FinanceGoalStatus.COMPLETED.value:
                    # 帳戶餘額跌破目標，回傳值顯示恢復進行中（DB 由交易刪除路徑維護）
                    read = read.model_copy(update={"status": FinanceGoalStatus.ACTIVE.value})
        return read

    async def _persist_linked_goal_sync(self, user_id: int, goal: FinanceGoal) -> None:
        """綁定帳戶目標：將帳戶餘額與衍生 status 寫入 DB。"""
        if goal.linked_account_id is None:
            return
        account = await self.account_repo.get_by_user_and_id(user_id, goal.linked_account_id)
        if account is None or account.deleted_at is not None:
            return
        sync_data = build_linked_goal_sync_update(
            current_balance=account.current_balance,
            target_amount=goal.target_amount,
            current_status=goal.status,
        )
        await self.goal_repo.update(goal.id, sync_data)
