"""購物車 API 整合測試共用工具：顧客、餐次、菜色、購物車的建立與快照（issue #22）。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy import func, select

from app.core.config import settings
from app.features.restaurant.models import Cart, CartItem
from app.shared.constants import CartStatus, MealSessionStatus
from app.utils.date_utils import now_utc, today_tpe
from tests.integration.api.restaurant_test_support import ADMIN_MENU_ITEMS, admin_headers, create_menu_item, data_of
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, CartFactory, MealSessionFactory, MealSessionItemFactory

CART_ROOT = f"{settings.API_V1_STR}/restaurant"
_SETTINGS = f"{settings.API_V1_STR}/admin/restaurant/settings"


@dataclass
class CartSetup:
    client: AsyncClient
    admin: dict[str, str]
    headers: dict[str, str]
    user_id: int
    users: ApiUserFactory
    sessions: MealSessionFactory
    items: MealSessionItemFactory
    carts: CartFactory
    db: AsyncSessionFactory

    async def user(self) -> tuple[int, dict[str, str]]:
        user = await self.users.create()
        return user.user_id, auth_headers(await async_login(self.client, user))

    async def meal(
        self,
        day: int = 3,
        *,
        status: MealSessionStatus = MealSessionStatus.PUBLISHED,
        cutoff: datetime | None = None,
        deleted_at: datetime | None = None,
    ) -> int:
        return await self.sessions.create(
            service_date=today_tpe() + timedelta(days=day), status=status, order_cutoff_at=cutoff, deleted_at=deleted_at
        )

    async def item(  # noqa: PLR0913
        self,
        session_id: int,
        *,
        capacity: int = 30,
        sold: int = 0,
        open_for_new: bool = True,
        active: bool = True,
        deleted: bool = False,
    ) -> tuple[int, int]:
        menu = await create_menu_item(self.client, self.admin, name=f"便當{uuid4().hex[:10]}", is_active=active)
        if deleted:
            data_of(await self.client.delete(f"{ADMIN_MENU_ITEMS}{menu['id']}", headers=self.admin))
        item_id = await self.items.create(
            meal_session_id=session_id,
            menu_item_id=menu["id"],
            capacity=capacity,
            sold_qty=sold,
            is_open_for_new=open_for_new,
        )
        return item_id, menu["id"]

    async def put(
        self, session_id: int, item_id: int, quantity: int, headers: dict[str, str] | None = None
    ) -> Response:
        return await self.client.put(
            f"{CART_ROOT}/sessions/{session_id}/cart/items/{item_id}",
            headers=headers if headers is not None else self.headers,
            json={"quantity": quantity},
        )

    async def seed(  # noqa: PLR0913
        self,
        session_id: int,
        lines: dict[int, int],
        *,
        user_id: int | None = None,
        expires_at: datetime | None = None,
        status: CartStatus = CartStatus.ACTIVE,
    ) -> int:
        return await self.carts.create(
            user_id=user_id if user_id is not None else self.user_id,
            meal_session_id=session_id,
            expires_at=expires_at if expires_at is not None else now_utc() + timedelta(minutes=5),
            lines=lines,
            status=status,
        )

    async def settings(self, **values: int) -> None:
        data_of(await self.client.patch(_SETTINGS, headers=self.admin, json=values))

    async def snapshot(self, cart_id: int) -> tuple[str, datetime, int, tuple[datetime, ...]]:
        async with self.db() as session:
            cart = await session.get(Cart, cart_id)
            assert cart is not None
            count = await session.scalar(select(func.count()).select_from(CartItem).where(CartItem.cart_id == cart_id))
            assert count is not None
            timestamps = await session.scalars(
                select(CartItem.updated_at).where(CartItem.cart_id == cart_id).order_by(CartItem.id)
            )
            return cart.status, cart.updated_at, count, tuple(timestamps)


@pytest_asyncio.fixture
async def cart_setup(  # noqa: PLR0913
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    meal_session_factory: MealSessionFactory,
    meal_session_item_factory: MealSessionItemFactory,
    cart_factory: CartFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> CartSetup:
    admin = await admin_headers(async_client)
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))
    return CartSetup(
        async_client,
        admin,
        headers,
        credentials.user_id,
        api_user_factory,
        meal_session_factory,
        meal_session_item_factory,
        cart_factory,
        transactional_session_factory,
    )


def expiry(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def assert_error(response: Response, status: int, message: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["code"] == {404: "RES_NOT_FOUND", 409: "RES_CONFLICT"}[status]
    assert response.json()["message"] == message
