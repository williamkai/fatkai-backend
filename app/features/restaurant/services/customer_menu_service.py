from app.core.exceptions import NotFoundError
from app.features.restaurant.constants import MEAL_SESSION_UNAVAILABLE_MESSAGE
from app.features.restaurant.models import MealSessionItem
from app.features.restaurant.repositories import CartRepository, MealSessionItemRepository, MealSessionRepository
from app.features.restaurant.schemas.customer_menu_schema import (
    CustomerMealSessionListParams,
    CustomerMealSessionMenuRead,
    CustomerMealSessionRead,
    CustomerMenuEntryRead,
)
from app.shared.base_schema import PageData
from app.utils.date_utils import now_utc


class CustomerMenuService:
    """顧客端唯讀：接單中的訂購餐次列表與單一餐次菜單（issue #21）；不寫入，不 commit。"""

    def __init__(
        self,
        meal_session_repo: MealSessionRepository,
        meal_session_item_repo: MealSessionItemRepository,
        cart_repo: CartRepository,
    ) -> None:
        self.meal_session_repo = meal_session_repo
        self.meal_session_item_repo = meal_session_item_repo
        self.cart_repo = cart_repo

    async def list_accepting_meal_sessions(
        self, params: CustomerMealSessionListParams
    ) -> PageData[CustomerMealSessionRead]:
        result = await self.meal_session_repo.list_accepting(now=now_utc(), **params.model_dump())
        return PageData.from_pagination(result, [CustomerMealSessionRead.model_validate(s) for s in result.items])

    async def get_meal_session_menu(self, meal_session_id: int) -> CustomerMealSessionMenuRead:
        meal_session = await self.meal_session_repo.get_visible_to_customer(meal_session_id)
        if meal_session is None:
            raise NotFoundError(message=MEAL_SESSION_UNAVAILABLE_MESSAGE)
        items = await self.meal_session_item_repo.list_menu_for_session(meal_session_id)
        reserved = await self.cart_repo.reserved_by_session(meal_session_id, now_utc())
        return CustomerMealSessionMenuRead(
            **CustomerMealSessionRead.model_validate(meal_session).model_dump(),
            items=[self._to_entry(item, reserved.get(item.id, 0)) for item in items],
        )

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _to_entry(item: MealSessionItem, reserved_qty: int) -> CustomerMenuEntryRead:
        """扣除已售與有效保留；無法供餐取消可能使餘額為負，因此最低為 0。"""
        menu_item = item.menu_item
        return CustomerMenuEntryRead(
            id=item.id,
            menu_item_id=menu_item.id,
            name=menu_item.name,
            description=menu_item.description,
            price=menu_item.price,
            image_url=menu_item.image_url,
            calories=menu_item.calories,
            protein=menu_item.protein,
            fat=menu_item.fat,
            carbohydrates=menu_item.carbohydrates,
            sodium=menu_item.sodium,
            is_open_for_new=item.is_open_for_new,
            available_qty=max(0, item.capacity - item.sold_qty - reserved_qty),
        )
