from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.database.postgres import execute_write
from app.features.restaurant.constants import CART_LOCK_NAMESPACE
from app.features.restaurant.models import Cart, CartItem, MealSession, MealSessionItem, MenuItem
from app.shared.base_repository import BaseRepository
from app.shared.constants import CartStatus
from app.shared.types import LoaderOptions


class CartRepository(BaseRepository[Cart]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Cart, db=db)

    async def lock_user(self, user_id: int) -> None:
        await self.db.execute(select(func.pg_advisory_xact_lock(CART_LOCK_NAMESPACE, user_id)))

    async def get_active(self, user_id: int, meal_session_id: int, now: datetime) -> Cart | None:
        conditions = [Cart.user_id == user_id, Cart.meal_session_id == meal_session_id, *self._active_conditions(now)]
        stmt = select(Cart).where(*conditions).options(*self._read_opts()).execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def list_active(self, user_id: int, now: datetime) -> Sequence[Cart]:
        conditions = [Cart.user_id == user_id, *self._active_conditions(now)]
        stmt = (
            select(Cart)
            .join(Cart.meal_session)
            .where(*conditions)
            .order_by(MealSession.service_date, MealSession.pickup_start_at, MealSession.id)
            .options(*self._read_opts())
        )
        return (await self.db.execute(stmt)).scalars().all()

    async def count_active(self, user_id: int, now: datetime) -> int:
        conditions = [Cart.user_id == user_id, *self._active_conditions(now)]
        stmt = select(func.count()).select_from(Cart).where(*conditions)
        return int((await self.db.execute(stmt)).scalar_one())

    async def sum_active_quantity(self, user_id: int, now: datetime) -> int:
        conditions = [Cart.user_id == user_id, *self._active_conditions(now)]
        stmt = select(func.coalesce(func.sum(CartItem.quantity), 0)).join(Cart).where(*conditions)
        return int((await self.db.execute(stmt)).scalar_one())

    async def abandon_expired(self, user_id: int, meal_session_id: int, now: datetime) -> None:
        conditions = [
            Cart.user_id == user_id,
            Cart.meal_session_id == meal_session_id,
            Cart.status == CartStatus.ACTIVE,
            Cart.expires_at <= now,
        ]
        await execute_write(self.db, update(Cart).where(*conditions).values(status=CartStatus.ABANDONED))
        await self._save_to_db()

    async def abandon_session(self, meal_session_id: int) -> None:
        conditions = [Cart.meal_session_id == meal_session_id, Cart.status == CartStatus.ACTIVE]
        await execute_write(self.db, update(Cart).where(*conditions).values(status=CartStatus.ABANDONED))
        await self._save_to_db()

    async def reserved_by_session(self, meal_session_id: int, now: datetime) -> dict[int, int]:
        conditions = [Cart.meal_session_id == meal_session_id, *self._active_conditions(now)]
        stmt = (
            select(CartItem.meal_session_item_id, func.sum(CartItem.quantity))
            .join(Cart)
            .where(*conditions)
            .group_by(CartItem.meal_session_item_id)
        )
        return {item_id: int(quantity) for item_id, quantity in (await self.db.execute(stmt)).all()}

    async def reserved_for_item(
        self, meal_session_item_id: int, now: datetime, exclude_cart_id: int | None = None
    ) -> int:
        conditions = [CartItem.meal_session_item_id == meal_session_item_id, *self._active_conditions(now)]
        if exclude_cart_id is not None:
            conditions.append(Cart.id != exclude_cart_id)
        stmt = select(func.coalesce(func.sum(CartItem.quantity), 0)).join(Cart).where(*conditions)
        return int((await self.db.execute(stmt)).scalar_one())

    async def create_line(self, cart_id: int, meal_session_item_id: int, quantity: int) -> None:
        self.db.add(CartItem(cart_id=cart_id, meal_session_item_id=meal_session_item_id, quantity=quantity))
        await self._save_to_db()

    async def update_line(self, line: CartItem, quantity: int) -> None:
        line.quantity = quantity
        await self._save_to_db()

    async def delete_line(self, line: CartItem) -> None:
        await self.db.delete(line)
        await self._save_to_db()

    async def abandon_cart(self, cart: Cart) -> None:
        cart.status = CartStatus.ABANDONED
        await self._save_to_db()

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _active_conditions(now: datetime) -> tuple[ColumnElement[bool], ...]:
        return (Cart.status == CartStatus.ACTIVE, Cart.expires_at > now)

    @staticmethod
    def _read_opts() -> LoaderOptions:
        return (
            joinedload(Cart.meal_session),
            selectinload(Cart.items)
            .joinedload(CartItem.meal_session_item)
            .joinedload(MealSessionItem.menu_item)
            .joinedload(MenuItem.image_file),
        )
