from datetime import datetime
from uuid import UUID

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.features.life_calculator.models import LifeGoal
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import now_utc


class LifeGoalRepository(BaseRepository[LifeGoal]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=LifeGoal, db=db)

    async def get_owned_by_id(self, record_id: int, user_id: int) -> LifeGoal | None:
        """owner-scope 查詢：他人的 ID 與不存在／已刪除的 ID 都回 None，避免以 ID 探測他人資源（L-058）。"""
        conditions = [self.model.id == record_id, self.model.user_id == user_id]
        stmt = select(self.model).where(*conditions).options(*self._read_opts())
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_owned_by_id_for_update(self, record_id: int, user_id: int) -> LifeGoal | None:
        """owner-scope 並鎖定列：PATCH 以鎖定後的現值合併驗證，避免並行寫入繞過不變量（M-023）。"""
        conditions = [self.model.id == record_id, self.model.user_id == user_id]
        stmt = select(self.model).where(*conditions).options(*self._read_opts()).with_for_update(of=self.model)
        stmt = self._filter_not_deleted(stmt)
        return (await self.db.execute(stmt)).scalars().first()

    async def search_goals(
        self,
        user_id: int,
        person_id: int | None,
        status: str | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[LifeGoal]:
        stmt = select(self.model).where(self.model.user_id == user_id).options(*self._read_opts())

        if person_id is not None:
            stmt = stmt.where(self.model.person_id == person_id)
        if status is not None:
            stmt = stmt.where(self.model.status == status)

        stmt = stmt.order_by(desc(self.model.created_at))
        stmt = self._filter_not_deleted(stmt)
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> LifeGoal | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[LifeGoal]:
        """[PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動紀錄。"""
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者的 LifeGoal 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    async def unbind_person(self, person_id: int) -> None:
        """刪除追蹤對象時，將所有綁定該對象的目標 person_id 清空（flush only，不 commit）。"""
        stmt = (
            update(self.model)
            .where(self.model.person_id == person_id)
            .values(person_id=None, updated_at=now_utc())
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self._save_to_db()

    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (noload(LifeGoal.user), noload(LifeGoal.person))
