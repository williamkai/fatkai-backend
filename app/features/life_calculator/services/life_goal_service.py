from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.life_calculator.models import LifeGoal
from app.features.life_calculator.repositories import LifeCalculatorPersonRepository, LifeGoalRepository
from app.features.life_calculator.schemas.life_goal_schema import (
    LifeGoalCreate,
    LifeGoalRead,
    LifeGoalSearchParams,
    LifeGoalSyncParams,
    LifeGoalSyncRead,
    LifeGoalUpdate,
)
from app.shared.base_schema import PageData
from app.shared.security import TokenUser

_QUANTITY_DEPENDENT_FIELDS = ("current_quantity", "quantity_unit", "quantity_step")
_QUANTITY_REQUIRED_FIELDS = ("current_quantity", "quantity_step")
_QUANTITY_FIELDS = frozenset({"target_quantity", *_QUANTITY_DEPENDENT_FIELDS})


class LifeGoalService:
    def __init__(
        self,
        session: AsyncSession,
        goal_repo: LifeGoalRepository,
        person_repo: LifeCalculatorPersonRepository,
    ) -> None:
        self.session = session
        self.goal_repo = goal_repo
        self.person_repo = person_repo

    async def create_goal(self, user_id: int, obj_in: LifeGoalCreate) -> LifeGoalRead:
        goal = await self._create_goal_uncommitted(user_id, obj_in)
        await self.session.commit()
        return LifeGoalRead.model_validate(goal)

    async def search_goals(self, user_id: int, params: LifeGoalSearchParams) -> PageData[LifeGoalRead]:
        page_data = await self.goal_repo.search_goals(
            user_id=user_id,
            person_id=params.person_id,
            status=params.status.value if params.status else None,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(page_data, [LifeGoalRead.model_validate(m) for m in page_data.items])

    async def sync_goals(self, user_id: int, params: LifeGoalSyncParams) -> PageData[LifeGoalSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動紀錄（含已刪除），供裝置分頁追上伺服器狀態。"""
        page_data = await self.goal_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(page_data, [LifeGoalSyncRead.model_validate(m) for m in page_data.items])

    async def update_goal(self, goal_id: int, current_user: TokenUser, obj_in: LifeGoalUpdate) -> LifeGoalRead:
        goal = await self.goal_repo.get_owned_by_id_for_update(goal_id, current_user.user_id)
        if not goal:
            raise NotFoundError(message="找不到該目標")

        update_data = obj_in.model_dump(exclude_unset=True)
        if "person_id" in update_data and update_data["person_id"] is not None:
            await self._assert_person_owned(current_user.user_id, update_data["person_id"])
        self._apply_quantity_invariants(goal, update_data)

        updated = await self.goal_repo.update_instance(goal, update_data)
        await self.session.commit()
        return LifeGoalRead.model_validate(updated)

    async def delete_goal(self, goal_id: int, current_user: TokenUser) -> bool:
        goal = await self.goal_repo.get_owned_by_id(goal_id, current_user.user_id)
        if not goal:
            raise NotFoundError(message="找不到該目標")
        deleted = await self.goal_repo.soft_delete(goal_id)
        if not deleted:
            raise NotFoundError(message="找不到該目標")
        await self.session.commit()
        return True

    async def _create_goal_uncommitted(self, user_id: int, obj_in: LifeGoalCreate) -> LifeGoal:
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        existing = await self.goal_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        if obj_in.person_id is not None:
            await self._assert_person_owned(user_id, obj_in.person_id)

        data: dict[str, Any] = obj_in.model_dump()
        data["user_id"] = user_id
        try:
            async with self.session.begin_nested():
                return await self.goal_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # life_goals 除了 client_uuid 沒有其他唯一約束，IntegrityError 只可能是 race。
                raced = await self.goal_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
                raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
            raise

    @staticmethod
    def _apply_quantity_invariants(goal: LifeGoal, update_data: dict[str, Any]) -> None:
        """以 DB 現值合併 PATCH 後維持量化欄位不變量（M-011）：
        - 合併後 `target_quantity` 為 NULL：`current_quantity`／`quantity_unit`／`quantity_step` 不可被設為非 NULL；
        - 合併後 `target_quantity` 非 NULL：`current_quantity`／`quantity_step` 不可被清成 NULL；
          原本不量化的目標首次量化時，補上與建立時相同的預設值（current=0、step=1）。
        `LifeGoalUpdate` 只能處理「明確清除 target」的方向，其餘情況需要 DB 現值才能判斷。"""
        if not _QUANTITY_FIELDS.intersection(update_data):
            return
        target = update_data.get("target_quantity", goal.target_quantity)
        if target is None:
            if any(update_data.get(field) is not None for field in _QUANTITY_DEPENDENT_FIELDS):
                raise BusinessError(message="未設定目標總量（target_quantity）時，不可設定累積量、單位或步進值")
            return
        if goal.target_quantity is None:
            if update_data.get("current_quantity") is None:
                update_data["current_quantity"] = 0
            if update_data.get("quantity_step") is None:
                update_data["quantity_step"] = 1
        for field in _QUANTITY_REQUIRED_FIELDS:
            if field in update_data and update_data[field] is None:
                raise BusinessError(message="已設定目標總量的目標，累積量與步進值不可清空")

    async def _assert_person_owned(self, user_id: int, person_id: int) -> None:
        person = await self.person_repo.get_owned_by_id_for_share(person_id, user_id)
        if not person:
            raise BusinessError(message="指定的追蹤對象不存在或不屬於此使用者")
