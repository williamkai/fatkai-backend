from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.finance.models import FinanceGoal
from app.features.finance.repositories import FinanceGoalRepository
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate


class FinanceGoalService:
    def __init__(
        self,
        session: AsyncSession,
        goal_repo: FinanceGoalRepository,
    ) -> None:
        self.session = session
        self.goal_repo = goal_repo

    async def create_goal(self, user_id: int, obj_in: GoalCreate) -> GoalRead:
        """建立財務目標。"""
        data = obj_in.model_dump()
        data["user_id"] = user_id
        data["current_amount"] = 0
        goal = await self.goal_repo.create(data)
        await self.session.commit()
        await self.session.refresh(goal)
        return GoalRead.model_validate(goal)

    async def list_goals(self, user_id: int, status: str | None = None) -> list[GoalRead]:
        """列出使用者的財務目標（可依狀態篩選）。"""
        goals = await self.goal_repo.list_by_user(user_id=user_id, status=status)
        return [GoalRead.model_validate(g) for g in goals]

    async def get_goal(self, user_id: int, goal_id: int) -> GoalRead:
        """取得單一財務目標詳細資訊。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        return GoalRead.model_validate(goal)

    async def update_goal(self, user_id: int, goal_id: int, obj_in: GoalUpdate) -> GoalRead:
        """修改財務目標資訊（current_amount 不可手動修改，由交易自動維護）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        update_data = obj_in.model_dump(exclude_unset=True)
        if update_data:
            await self.goal_repo.update(goal.id, update_data)
        await self.session.commit()
        updated = await self.goal_repo.get_by_user_and_id(user_id, goal_id)
        return GoalRead.model_validate(updated)

    async def delete_goal(self, user_id: int, goal_id: int) -> bool:
        """刪除財務目標（軟刪除；已關聯的交易不受影響，goal_id 欄位保留）。"""
        goal = await self._get_authorized_goal(user_id, goal_id)
        await self.goal_repo.delete(goal.id)
        await self.session.commit()
        return True

    async def _get_authorized_goal(self, user_id: int, goal_id: int) -> FinanceGoal:
        """取得目標並驗證所有權（IDOR 防護）。"""
        goal = await self.goal_repo.get_by_user_and_id(user_id=user_id, goal_id=goal_id)
        if not goal:
            raise NotFoundError(message="找不到該財務目標")
        return goal
