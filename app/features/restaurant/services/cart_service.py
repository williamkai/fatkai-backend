from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.restaurant.constants import MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE, MEAL_SESSION_UNAVAILABLE_MESSAGE
from app.features.restaurant.models import Cart, CartItem, MealSession, MealSessionItem, RestaurantSettings
from app.features.restaurant.repositories import (
    CartRepository,
    MealSessionItemRepository,
    MealSessionRepository,
    RestaurantSettingsRepository,
)
from app.features.restaurant.schemas.cart_schema import CartItemRead, CartNutritionTotal, CartRead, MyCartsRead
from app.features.restaurant.schemas.customer_menu_schema import CustomerMealSessionRead
from app.shared.constants import MealSessionStatus
from app.shared.numeric import decimal_round, to_decimal
from app.utils.date_utils import now_utc

_CALORIES_PLACES = 1
_NUTRIENT_PLACES = 2
_SODIUM_PLACES = 0
_MISSING_SETTINGS_MESSAGE = "餐廳設定不存在，請確認資料庫 migration 已執行"
_STOPPED_SESSION_MESSAGE = "本餐次已停止接單"
_STOPPED_ITEM_MESSAGE = "這道菜已停止供應"


class CartService:
    def __init__(
        self,
        session: AsyncSession,
        cart_repo: CartRepository,
        meal_session_repo: MealSessionRepository,
        meal_session_item_repo: MealSessionItemRepository,
        restaurant_settings_repo: RestaurantSettingsRepository,
    ) -> None:
        self.session = session
        self.cart_repo = cart_repo
        self.meal_session_repo = meal_session_repo
        self.meal_session_item_repo = meal_session_item_repo
        self.restaurant_settings_repo = restaurant_settings_repo

    async def set_item_quantity(
        self, user_id: int, meal_session_id: int, meal_session_item_id: int, quantity: int
    ) -> CartRead | None:
        await self.cart_repo.lock_user(user_id)
        meal_session = await self.meal_session_repo.get_visible_for_share(meal_session_id)
        if meal_session is None:
            raise NotFoundError(message=MEAL_SESSION_UNAVAILABLE_MESSAGE)
        item = await self.meal_session_item_repo.get_customer_item_for_update(meal_session_id, meal_session_item_id)
        if item is None:
            raise NotFoundError(message=MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE)
        now = now_utc()
        cart = await self.cart_repo.get_active(user_id, meal_session_id, now)
        line = next((entry for entry in cart.items if entry.meal_session_item_id == item.id), None) if cart else None
        old_quantity = line.quantity if line else 0
        if quantity == old_quantity:
            return self._to_cart(cart) if cart else None
        if quantity > old_quantity:
            settings = await self._check_increase(user_id, meal_session, item, cart, old_quantity, quantity, now)
            if cart is None:
                cart = await self._create_cart(user_id, meal_session, settings, now)
        if cart is None:
            raise DatabaseError(message="購物車狀態異常")
        await self._write_line(cart, line, item.id, quantity)
        await self.session.commit()
        cart = await self.cart_repo.get_active(user_id, meal_session_id, now_utc())
        return self._to_cart(cart) if cart else None

    async def get_session_cart(self, user_id: int, meal_session_id: int) -> CartRead | None:
        if await self.meal_session_repo.get_visible_to_customer(meal_session_id) is None:
            raise NotFoundError(message=MEAL_SESSION_UNAVAILABLE_MESSAGE)
        cart = await self.cart_repo.get_active(user_id, meal_session_id, now_utc())
        return self._to_cart(cart) if cart else None

    async def list_my_carts(self, user_id: int) -> MyCartsRead:
        settings = await self._get_settings()
        carts = [self._to_cart(cart) for cart in await self.cart_repo.list_active(user_id, now_utc())]
        return MyCartsRead(
            carts=carts,
            active_cart_count=len(carts),
            max_active_carts=settings.max_active_carts_per_user,
            total_quantity=sum(cart.total_quantity for cart in carts),
            max_total_quantity=settings.max_cart_quantity_per_user,
        )

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_settings(self) -> RestaurantSettings:
        settings = await self.restaurant_settings_repo.get_current()
        if settings is None:
            raise DatabaseError(message=_MISSING_SETTINGS_MESSAGE)
        return settings

    async def _check_increase(  # noqa: PLR0913
        self,
        user_id: int,
        meal_session: MealSession,
        item: MealSessionItem,
        cart: Cart | None,
        old_quantity: int,
        quantity: int,
        now: datetime,
    ) -> RestaurantSettings:
        if meal_session.status != MealSessionStatus.PUBLISHED or now >= meal_session.order_cutoff_at:
            raise ConflictError(message=_STOPPED_SESSION_MESSAGE)
        if not item.is_open_for_new:
            raise ConflictError(message=_STOPPED_ITEM_MESSAGE)
        settings = await self._get_settings()
        if cart is None and await self.cart_repo.count_active(user_id, now) >= settings.max_active_carts_per_user:
            raise ConflictError(message=f"最多只能同時保留 {settings.max_active_carts_per_user} 台購物車")
        total = await self.cart_repo.sum_active_quantity(user_id, now)
        if total - old_quantity + quantity > settings.max_cart_quantity_per_user:
            raise ConflictError(message=f"所有購物車合計最多 {settings.max_cart_quantity_per_user} 份")
        reserved = await self.cart_repo.reserved_for_item(item.id, now, cart.id if cart else None)
        available = max(0, item.capacity - item.sold_qty - reserved)
        if quantity > available:
            raise ConflictError(message=f"可用量不足，目前最多可選 {available} 份")
        return settings

    async def _create_cart(
        self, user_id: int, meal_session: MealSession, settings: RestaurantSettings, now: datetime
    ) -> Cart:
        await self.cart_repo.abandon_expired(user_id, meal_session.id, now)
        return await self.cart_repo.create(
            {
                "user_id": user_id,
                "meal_session_id": meal_session.id,
                "expires_at": min(now + timedelta(minutes=settings.cart_hold_minutes), meal_session.order_cutoff_at),
            }
        )

    async def _write_line(self, cart: Cart, line: CartItem | None, item_id: int, quantity: int) -> None:
        if line is None:
            await self.cart_repo.create_line(cart.id, item_id, quantity)
        elif quantity:
            await self.cart_repo.update_line(line, quantity)
        else:
            await self.cart_repo.delete_line(line)
            if len(cart.items) == 1:
                await self.cart_repo.abandon_cart(cart)

    @staticmethod
    def _to_line(line: CartItem) -> CartItemRead:
        session_item = line.meal_session_item
        item = session_item.menu_item
        return CartItemRead(
            meal_session_item_id=session_item.id,
            menu_item_id=item.id,
            name=item.name,
            image_url=item.image_url,
            price=item.price,
            quantity=line.quantity,
            subtotal=item.price * line.quantity,
            calories=item.calories,
            protein=item.protein,
            fat=item.fat,
            carbohydrates=item.carbohydrates,
            sodium=item.sodium,
            is_open_for_new=session_item.is_open_for_new,
        )

    @classmethod
    def _to_cart(cls, cart: Cart) -> CartRead:
        lines = [cls._to_line(line) for line in sorted(cart.items, key=lambda line: line.meal_session_item_id)]
        return CartRead(
            id=cart.id,
            meal_session=CustomerMealSessionRead.model_validate(cart.meal_session),
            expires_at=cart.expires_at,
            items=lines,
            total_quantity=sum(line.quantity for line in lines),
            total_amount=sum(line.subtotal for line in lines),
            nutrition_total=CartNutritionTotal(
                calories=cls._total(lines, "calories", _CALORIES_PLACES),
                protein=cls._total(lines, "protein", _NUTRIENT_PLACES),
                fat=cls._total(lines, "fat", _NUTRIENT_PLACES),
                carbohydrates=cls._total(lines, "carbohydrates", _NUTRIENT_PLACES),
                sodium=cls._total(lines, "sodium", _SODIUM_PLACES),
            ),
        )

    @staticmethod
    def _total(
        lines: list[CartItemRead], field: Literal["calories", "protein", "fat", "carbohydrates", "sodium"], places: int
    ) -> Decimal:
        total = sum((to_decimal(getattr(line, field)) * line.quantity for line in lines), Decimal(0))
        return decimal_round(to_decimal(total), places)
