from datetime import datetime
from uuid import UUID

from sqlalchemy import asc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.features.life_calculator.models import LifeCalculatorPerson
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class LifeCalculatorPersonRepository(BaseRepository[LifeCalculatorPerson]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=LifeCalculatorPerson, db=db)

    async def get_owned_by_id(self, record_id: int, user_id: int) -> LifeCalculatorPerson | None:
        """owner-scope 查詢：他人的 ID 與不存在／已刪除的 ID 都回 None，避免以 ID 探測他人資源（L-058）。"""
        conditions = [self.model.id == record_id, self.model.user_id == user_id]
        stmt = select(self.model).where(*conditions).options(*self._read_opts())
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_owned_by_id_for_share(self, record_id: int, user_id: int) -> LifeCalculatorPerson | None:
        """owner-scope 並加共享列鎖：綁定 Goal 期間 Person 的軟刪除 UPDATE 會等待（M-022）。"""
        conditions = [self.model.id == record_id, self.model.user_id == user_id]
        stmt = (
            select(self.model).where(*conditions).options(*self._read_opts()).with_for_update(read=True, of=self.model)
        )
        stmt = self._filter_not_deleted(stmt)
        return (await self.db.execute(stmt)).scalars().first()

    async def list_by_user(self, user_id: int) -> list[LifeCalculatorPerson]:
        """列出使用者所有追蹤對象（自己＋家人），數量通常很少，不分頁。"""
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id)
            .options(*self._read_opts())
            .order_by(asc(self.model.created_at))
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def count_by_user(self, user_id: int) -> int:
        """使用者目前有效（未軟刪除）的追蹤對象數量，供建立上限檢查使用。"""
        stmt = select(func.count()).select_from(self.model).where(self.model.user_id == user_id)
        stmt = self._filter_not_deleted(stmt)
        return int((await self.db.execute(stmt)).scalar() or 0)

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> LifeCalculatorPerson | None:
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
    ) -> PaginationResult[LifeCalculatorPerson]:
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
        """[PWA 同步檢查點] 這個使用者的 LifeCalculatorPerson 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (noload(LifeCalculatorPerson.user),)
