from datetime import datetime
from typing import Any, cast

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.postgres import execute_write
from app.features.shop.models import Order, OrderLine
from app.shared.base_repository import BaseRepository
from app.shared.constants import OrderFulfilmentStatus, OrderStatus
from app.shared.types import LoaderOptions, PaginationResult


class OrderRepository(BaseRepository[Order]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Order, db=db)

    async def get_detail(self, order_number: str, *, user_id: int | None) -> Order | None:
        conditions = self._owner_conditions(user_id)
        conditions.append(self.model.order_number == order_number)
        stmt = (
            select(self.model)
            .where(*conditions)
            .options(*self._detail_opts())
            .with_for_update(of=self.model)
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_for_payment(self, order_id: int) -> Order:
        """僅由已驗簽通知取得的 Payment.order_id 查詢並鎖定 Order。"""
        conditions = [self.model.id == order_id]
        stmt = select(self.model).where(*conditions).with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalar_one()

    async def paginate_orders(  # noqa: PLR0913
        self,
        *,
        user_id: int | None,
        page: int,
        per_page: int,
        status: OrderStatus | None = None,
        fulfilment_status: OrderFulfilmentStatus | None = None,
        order_number_prefix: str | None = None,
    ) -> PaginationResult[Order]:
        """user_id 為 None 僅供 Admin 路徑；User 路徑一律帶入擁有者。"""
        conditions = self._owner_conditions(user_id)
        if status is not None:
            conditions.append(self.model.status == status)
        if fulfilment_status is not None:
            conditions.append(self.model.fulfilment_status == fulfilment_status)
        if order_number_prefix is not None:
            conditions.append(self.model.order_number.startswith(order_number_prefix, autoescape=True))
        stmt = (
            select(self.model)
            .where(*conditions)
            .options(*self._lines_opts())
            .order_by(self.model.created_at.desc(), self.model.id.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def expire_overdue(self, at: datetime, *, user_id: int | None) -> bool:
        conditions = self._owner_conditions(user_id)
        conditions += [self.model.status == OrderStatus.PENDING_PAYMENT, self.model.payment_deadline <= at]
        stmt = update(self.model).where(*conditions).values(status=OrderStatus.EXPIRED, updated_at=at)
        result = cast(CursorResult, await execute_write(self.db, stmt))
        await self.db.flush()
        return result.rowcount > 0

    async def create_lines(self, order_id: int, lines: list[dict[str, Any]]) -> None:
        await self._save_to_db([OrderLine(order_id=order_id, **values) for values in lines])

    @staticmethod
    def _owner_conditions(user_id: int | None) -> list[ColumnElement[bool]]:
        return [] if user_id is None else [Order.user_id == user_id]

    @staticmethod
    def _detail_opts() -> LoaderOptions:
        return (selectinload(Order.lines), selectinload(Order.payments))

    @staticmethod
    def _lines_opts() -> LoaderOptions:
        return (selectinload(Order.lines),)
