from datetime import date, datetime
from typing import Literal

from sqlalchemy import ColumnElement, asc, desc, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.restaurant.models import MealSession
from app.shared.base_repository import BaseRepository
from app.shared.constants import MealSessionStatus, MealType
from app.shared.types import PaginationResult


class MealSessionRepository(BaseRepository[MealSession]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=MealSession, db=db)

    async def list_for_admin(  # noqa: PLR0913
        self,
        *,
        start_date: date | None,
        end_date: date | None,
        status: MealSessionStatus | None,
        meal_type: MealType | None,
        order: Literal["asc", "desc"],
        page: int,
        per_page: int,
    ) -> PaginationResult[MealSession]:
        """後臺列表：排除已刪除，保留已取消；依供餐日、取餐開始與 id 同方向排序。"""
        conditions: list[ColumnElement[bool]] = [self.model.deleted_at.is_(None)]
        if start_date is not None:
            conditions.append(self.model.service_date >= start_date)
        if end_date is not None:
            conditions.append(self.model.service_date <= end_date)
        if status is not None:
            conditions.append(self.model.status == status)
        if meal_type is not None:
            conditions.append(self.model.meal_type == meal_type)
        direction = desc if order == "desc" else asc
        stmt = (
            select(self.model)
            .where(*conditions)
            .order_by(
                direction(self.model.service_date), direction(self.model.pickup_start_at), direction(self.model.id)
            )
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def list_accepting(self, *, now: datetime, page: int, per_page: int) -> PaginationResult[MealSession]:
        """顧客端列表：只列接單中，與 `MealSession.is_accepting_orders` 同一定義（issue #21 規則 2、3）。"""
        conditions = [
            self.model.deleted_at.is_(None),
            self.model.status == MealSessionStatus.PUBLISHED,
            self.model.order_cutoff_at > now,
        ]
        stmt = (
            select(self.model)
            .where(*conditions)
            .order_by(asc(self.model.service_date), asc(self.model.pickup_start_at), asc(self.model.id))
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_visible_to_customer(self, meal_session_id: int) -> MealSession | None:
        """顧客能讀的餐次：未刪除且已發布或已收單；截止已過仍可讀（issue #21 規則 4）。"""
        conditions = [
            self.model.id == meal_session_id,
            self.model.deleted_at.is_(None),
            self.model.status.in_([MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED]),
        ]
        return (await self.db.execute(select(self.model).where(*conditions))).scalars().first()

    async def get_visible_for_share(self, meal_session_id: int) -> MealSession | None:
        """鎖住顧客可讀的餐次，與後臺修改互斥並強制重讀。"""
        conditions = [
            self.model.id == meal_session_id,
            self.model.deleted_at.is_(None),
            self.model.status.in_([MealSessionStatus.PUBLISHED, MealSessionStatus.CLOSED]),
        ]
        stmt = (
            select(self.model).where(*conditions).with_for_update(read=True).execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def get_by_id_for_update(self, meal_session_id: int) -> MealSession | None:
        """鎖定未刪除的訂購餐次並強制重讀，讓狀態與時間檢查使用最新值。"""
        stmt = (
            select(self.model)
            .where(self.model.id == meal_session_id, self.model.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def is_slot_taken(self, service_date: date, meal_type: MealType, *, exclude_id: int | None = None) -> bool:
        """占位條件與部分唯一索引一致：同日同餐別、未刪除且未取消。"""
        conditions = [
            self.model.service_date == service_date,
            self.model.meal_type == meal_type,
            self.model.deleted_at.is_(None),
            self.model.status != MealSessionStatus.CANCELLED,
        ]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())
