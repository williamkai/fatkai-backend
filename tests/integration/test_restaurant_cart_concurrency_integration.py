"""購物車的真實多連線競爭；每個工作使用獨立 Session，前置資料在 finally 清除。"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.database.postgres import AsyncSessionLocal
from app.features.restaurant.models import MealSession, MealSessionItem, MenuItem
from app.features.restaurant.repositories import (
    CartRepository,
    MealSessionItemRepository,
    MealSessionRepository,
    MenuItemRepository,
    RestaurantSettingsRepository,
)
from app.features.restaurant.schemas.cart_schema import CartRead
from app.features.restaurant.schemas.meal_session_item_schema import MealSessionItemRead, MealSessionItemUpdate
from app.features.restaurant.schemas.restaurant_settings_schema import RestaurantSettingsUpdate
from app.features.restaurant.services import CartService, MealSessionItemService, RestaurantSettingsService
from app.features.user.models import User
from app.shared.constants import MealSessionStatus
from app.utils.date_utils import now_utc, today_tpe
from tests.utility.factory import ApiUserFactory, MealSessionFactory, MealSessionItemFactory, build_restaurant_menu_item

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass
class CartRace:
    users: list[int]
    meals: list[int]
    items: list[int]
    menu_id: int


def _cart_service(session: AsyncSession) -> CartService:
    return CartService(
        session,
        CartRepository(session),
        MealSessionRepository(session),
        MealSessionItemRepository(session),
        RestaurantSettingsRepository(session),
    )


def _item_service(session: AsyncSession) -> MealSessionItemService:
    return MealSessionItemService(
        session,
        MealSessionRepository(session),
        MenuItemRepository(session),
        MealSessionItemRepository(session),
        CartRepository(session),
    )


async def _set_cart_limit(value: int) -> int:
    async with AsyncSessionLocal() as session:
        service = RestaurantSettingsService(session, RestaurantSettingsRepository(session))
        old = (await service.get_settings()).max_active_carts_per_user
        await service.update_settings(RestaurantSettingsUpdate(max_active_carts_per_user=value))
        return old


@pytest_asyncio.fixture(loop_scope="session")
async def cart_race(transactional_app: FastAPI) -> AsyncIterator[CartRace]:
    users: list[int] = []
    meals: list[int] = []
    menu_ids: list[int] = []
    try:
        for _ in range(5):
            users.append((await ApiUserFactory(AsyncSessionLocal).create()).user_id)
        async with AsyncSessionLocal.begin() as session:
            menu = build_restaurant_menu_item(name=f"並行便當{uuid4().hex[:10]}")
            session.add(menu)
            await session.flush()
            menu_ids.append(menu.id)
        factory = MealSessionFactory(AsyncSessionLocal)
        for offset in (3, 4):
            meals.append(
                await factory.create(
                    service_date=today_tpe() + timedelta(days=offset), status=MealSessionStatus.PUBLISHED
                )
            )
        item_factory = MealSessionItemFactory(AsyncSessionLocal)
        items = [
            await item_factory.create(meal_session_id=meal, menu_item_id=menu_ids[0], capacity=3) for meal in meals
        ]
        yield CartRace(users, meals, items, menu_ids[0])
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(User).where(User.id.in_(users)))
            await session.execute(delete(MealSession).where(MealSession.id.in_(meals)))
            await session.execute(delete(MenuItem).where(MenuItem.id.in_(menu_ids)))


async def _put(user: int, meal: int, item: int, quantity: int) -> CartRead | ConflictError:
    async with AsyncSessionLocal() as session:
        try:
            result = await _cart_service(session).set_item_quantity(user, meal, item, quantity)
            assert result is not None
            return result
        except ConflictError as exc:
            return exc


async def _capacity(meal: int, item: int, value: int) -> MealSessionItemRead | ConflictError:
    async with AsyncSessionLocal() as session:
        try:
            return await _item_service(session).update_meal_session_item(
                meal, item, MealSessionItemUpdate(capacity=value)
            )
        except ConflictError as exc:
            return exc


async def _reservation(item: int) -> int:
    async with AsyncSessionLocal() as session:
        return await CartRepository(session).reserved_for_item(item, now_utc())


async def test_set_cart_item_given_concurrent_customers_will_not_oversell(cart_race: CartRace) -> None:
    async with asyncio.timeout(15):
        results = await asyncio.gather(
            *(_put(user, cart_race.meals[0], cart_race.items[0], 1) for user in cart_race.users)
        )
    assert sum(isinstance(result, CartRead) for result in results) == 3
    assert sum(isinstance(result, ConflictError) for result in results) == 2
    assert await _reservation(cart_race.items[0]) == 3


async def test_set_cart_item_given_concurrent_same_user_will_respect_cart_limit(cart_race: CartRace) -> None:
    previous = await _set_cart_limit(1)
    try:
        async with asyncio.timeout(15):
            results = await asyncio.gather(
                *(
                    _put(cart_race.users[0], meal, item, 1)
                    for meal, item in zip(cart_race.meals, cart_race.items, strict=True)
                )
            )
        assert sum(isinstance(result, CartRead) for result in results) == 1
        errors = [result for result in results if isinstance(result, ConflictError)]
        assert len(errors) == 1
        assert errors[0].message == "最多只能同時保留 1 台購物車"
    finally:
        await _set_cart_limit(previous)


async def test_capacity_update_and_cart_add_given_concurrent_requests_will_keep_invariant(cart_race: CartRace) -> None:
    meal, item = cart_race.meals[0], cart_race.items[0]
    assert not isinstance(await _capacity(meal, item, 5), ConflictError)
    async with asyncio.timeout(15):
        results = await asyncio.gather(_capacity(meal, item, 3), _put(cart_race.users[0], meal, item, 4))
    assert sum(isinstance(result, ConflictError) for result in results) == 1
    async with AsyncSessionLocal() as session:
        row = (
            await session.execute(
                select(MealSessionItem.capacity, MealSessionItem.sold_qty).where(MealSessionItem.id == item)
            )
        ).one()
    assert row.capacity >= row.sold_qty + await _reservation(item)
