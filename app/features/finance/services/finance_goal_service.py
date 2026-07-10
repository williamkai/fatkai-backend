from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceAccount, FinanceGoal
from app.features.finance.repositories import FinanceAccountRepository, FinanceGoalRepository
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate
from app.features.finance.utils.linked_goal_sync import build_linked_goal_sync_update
from app.shared.base_schema import PageData
from app.shared.constants import FinanceGoalStatus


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
        linked_account = await self._assert_account_bindable_for_goal(user_id, obj_in.linked_account_id)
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
            goal = await self.goal_repo.create(data)
            await self.session.commit()
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作") from db_err
            raise
        created = await self.goal_repo.get_by_user_and_id(user_id, goal.id)
        if not created:
            raise NotFoundError(message="找不到該財務目標")
        return await self._to_read(created)

    async def list_goals(
        self, user_id: int, status: str | None = None, page: int = 1, per_page: int = 50
    ) -> PageData[GoalRead]:
        """分頁列出使用者的財務目標（可依狀態篩選）。"""
        result = await self.goal_repo.paginate_by_user(user_id=user_id, status=status, page=page, per_page=per_page)
        items = [await self._to_read(g) for g in result.items]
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
        return await self._to_read(goal)

    async def update_goal(self, user_id: int, goal_id: int, obj_in: GoalUpdate) -> GoalRead:
        """修改財務目標資訊（進度由綁定帳戶餘額決定）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        update_data = obj_in.model_dump(exclude_unset=True)
        if "linked_account_id" in update_data:
            await self._assert_account_bindable_for_goal(user_id, update_data["linked_account_id"])
            if update_data["linked_account_id"] != goal.linked_account_id:
                await self._assert_no_non_archived_goal_on_account(
                    user_id,
                    update_data["linked_account_id"],
                    exclude_goal_id=goal.id,
                )
        if update_data:
            try:
                await self.goal_repo.update(goal.id, update_data)
            except DatabaseError as db_err:
                if isinstance(db_err.__cause__, IntegrityError):
                    raise ConflictError(message="此帳戶已有未封存的財務目標，請先封存後再操作") from db_err
                raise
        updated = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        if updated is None:
            raise NotFoundError(message="找不到該財務目標")
        await self._persist_linked_goal_sync(user_id, updated)
        await self.session.commit()
        refreshed = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        return await self._to_read(refreshed)  # type: ignore[arg-type]

    async def delete_goal(self, user_id: int, goal_id: int) -> bool:
        """刪除財務目標（軟刪除）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        await self.goal_repo.soft_delete(goal.id)
        await self.session.commit()
        return True

    async def _soft_delete_linked_goals_uncommitted(self, user_id: int, account_id: int) -> None:
        """連動軟刪綁定帳戶的未封存目標；僅 flush，不 commit。供封存帳戶 use case 組合。"""
        goals = await self.goal_repo.list_active_or_completed_linked_to_account(user_id, account_id)
        for goal in goals:
            await self.goal_repo.soft_delete(goal.id)

    async def list_active_goals(self, user_id: int) -> list[GoalRead]:
        """Dashboard 用：取得所有進行中目標（無分頁限制，避免截斷）。"""
        goals = await self.goal_repo.list_active_by_user(user_id)
        return [await self._to_read(g) for g in goals]

    # ── 內部輔助 ─────────────────────────────────────────────────────────────

    async def _get_authorized_goal(self, user_id: int, goal_id: int) -> FinanceGoal:
        """取得目標並驗證所有權（IDOR 防護）。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id=user_id, goal_id=goal_id)
        if not goal:
            raise NotFoundError(message="找不到該財務目標")
        return goal

    async def _assert_account_bindable_for_goal(self, user_id: int, account_id: int) -> FinanceAccount:
        """驗證帳戶可作為財務目標綁定（葉子帳戶、未封存）。"""
        account = await self.account_repo.get_by_user_and_id(user_id, account_id)
        if not account or account.deleted_at is not None:
            raise NotFoundError(message="找不到指定的綁定帳戶")
        container_parent_ids = await self.account_repo.parent_ids_with_children(user_id)
        if account.id in container_parent_ids:
            raise BusinessError(message="有子帳的父帳容器不可綁定目標，請選擇葉子帳戶")
        return account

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
        read = GoalRead.model_validate(goal)
        acc = goal.linked_account
        if acc and acc.deleted_at is None:
            current = Decimal(str(acc.current_balance))
            read = read.model_copy(update={"current_amount": current})
            if current >= read.target_amount and goal.status == FinanceGoalStatus.ACTIVE.value:
                read = read.model_copy(update={"status": FinanceGoalStatus.COMPLETED.value})
            elif current < read.target_amount and goal.status == FinanceGoalStatus.COMPLETED.value:
                read = read.model_copy(update={"status": FinanceGoalStatus.ACTIVE.value})
        return read

    async def _persist_linked_goal_sync(self, user_id: int, goal: FinanceGoal) -> None:
        """將綁定帳戶餘額與衍生 status 寫入 DB。"""
        account = await self.account_repo.get_by_user_and_id(user_id, goal.linked_account_id)
        if account is None or account.deleted_at is not None:
            raise BusinessError(message="綁定帳戶不存在或已封存")
        sync_data = build_linked_goal_sync_update(
            current_balance=account.current_balance,
            target_amount=goal.target_amount,
            current_status=goal.status,
        )
        await self.goal_repo.update(goal.id, sync_data)
