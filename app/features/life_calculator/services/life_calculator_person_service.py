from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, DatabaseError, NotFoundError
from app.features.life_calculator.constants import LIFE_CALCULATOR_PEOPLE_MAX_PER_USER
from app.features.life_calculator.models import LifeCalculatorPerson
from app.features.life_calculator.repositories import LifeCalculatorPersonRepository, LifeGoalRepository
from app.features.life_calculator.schemas.life_calculator_person_schema import (
    LifeCalculatorPersonCreate,
    LifeCalculatorPersonRead,
    LifeCalculatorPersonSyncParams,
    LifeCalculatorPersonSyncRead,
    LifeCalculatorPersonUpdate,
)
from app.shared.base_schema import PageData
from app.shared.security import TokenUser


class LifeCalculatorPersonService:
    def __init__(
        self,
        session: AsyncSession,
        person_repo: LifeCalculatorPersonRepository,
        goal_repo: LifeGoalRepository,
    ) -> None:
        self.session = session
        self.person_repo = person_repo
        self.goal_repo = goal_repo

    async def create_person(self, user_id: int, obj_in: LifeCalculatorPersonCreate) -> LifeCalculatorPersonRead:
        person = await self._create_person_uncommitted(user_id, obj_in)
        await self.session.commit()
        return LifeCalculatorPersonRead.model_validate(person)

    async def list_people(self, user_id: int) -> list[LifeCalculatorPersonRead]:
        """列出使用者所有追蹤對象，數量通常很少（自己＋家人），不分頁。"""
        people = await self.person_repo.list_by_user(user_id)
        return [LifeCalculatorPersonRead.model_validate(p) for p in people]

    async def sync_people(
        self, user_id: int, params: LifeCalculatorPersonSyncParams
    ) -> PageData[LifeCalculatorPersonSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動紀錄（含已刪除），供裝置分頁追上伺服器狀態。"""
        page_data = await self.person_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data,
            [LifeCalculatorPersonSyncRead.model_validate(m) for m in page_data.items],
        )

    async def update_person(
        self, person_id: int, current_user: TokenUser, obj_in: LifeCalculatorPersonUpdate
    ) -> LifeCalculatorPersonRead:
        person = await self.person_repo.get_by_id(person_id)
        if not person:
            raise NotFoundError(message="找不到該追蹤對象")
        if person.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權修改此追蹤對象")

        update_data = obj_in.model_dump(exclude_unset=True)
        updated = await self.person_repo.update_instance(person, update_data)
        await self.session.commit()
        return LifeCalculatorPersonRead.model_validate(updated)

    async def delete_person(self, person_id: int, current_user: TokenUser) -> bool:
        person = await self.person_repo.get_by_id(person_id)
        if not person:
            raise NotFoundError(message="找不到該追蹤對象")
        if person.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權刪除此追蹤對象")
        deleted = await self.person_repo.soft_delete(person_id)
        if not deleted:
            raise NotFoundError(message="找不到該追蹤對象")
        # 軟刪除是 UPDATE 而非真正 DELETE，DB 的 ON DELETE SET NULL 不會觸發，需顯式解除綁定。
        await self.goal_repo.unbind_person(person_id)
        await self.session.commit()
        return True

    async def _create_person_uncommitted(
        self, user_id: int, obj_in: LifeCalculatorPersonCreate
    ) -> LifeCalculatorPerson:
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        existing = await self._get_by_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        # 清單 API 不分頁，靠這裡的上限保證回應有界（見 constants.py 說明）。
        if await self.person_repo.count_by_user(user_id) >= LIFE_CALCULATOR_PEOPLE_MAX_PER_USER:
            raise BusinessError(message=f"追蹤對象最多 {LIFE_CALCULATOR_PEOPLE_MAX_PER_USER} 位，請先刪除不需要的對象")

        data: dict[str, Any] = obj_in.model_dump()
        data["user_id"] = user_id
        try:
            async with self.session.begin_nested():
                return await self.person_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # life_calculator_people 除了 client_uuid 沒有其他唯一約束，IntegrityError 只可能是 race。
                raced = await self._get_by_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
            raise

    async def _get_by_client_uuid(self, user_id: int, client_uuid: UUID) -> LifeCalculatorPerson | None:
        return await self.person_repo.get_by_user_and_client_uuid(user_id, client_uuid)
