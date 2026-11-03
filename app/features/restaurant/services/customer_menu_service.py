from app.core.exceptions import NotFoundError
from app.features.restaurant.models import MealSessionItem
from app.features.restaurant.repositories import MealSessionItemRepository, MealSessionRepository
from app.features.restaurant.schemas.customer_menu_schema import (
    CustomerMealSessionListParams,
    CustomerMealSessionMenuRead,
    CustomerMealSessionRead,
    CustomerMenuEntryRead,
)
from app.shared.base_schema import PageData
from app.utils.date_utils import now_utc

# 前端直接顯示 message；草稿、已取消、已刪除、不存在都用同一句，不透露是哪一種（issue #21 規則 4）
_UNAVAILABLE_MESSAGE = "訂購餐次不存在或未開放"


class CustomerMenuService:
    """顧客端唯讀：接單中的訂購餐次列表與單一餐次菜單（issue #21）；不寫入，不 commit。"""

    def __init__(
        self, meal_session_repo: MealSessionRepository, meal_session_item_repo: MealSessionItemRepository
    ) -> None:
        self.meal_session_repo = meal_session_repo
        self.meal_session_item_repo = meal_session_item_repo

    async def list_accepting_meal_sessions(
        self, params: CustomerMealSessionListParams
    ) -> PageData[CustomerMealSessionRead]:
        result = await self.meal_session_repo.list_accepting(now=now_utc(), **params.model_dump())
        return PageData.from_pagination(result, [CustomerMealSessionRead.model_validate(s) for s in result.items])

    async def get_meal_session_menu(self, meal_session_id: int) -> CustomerMealSessionMenuRead:
        meal_session = await self.meal_session_repo.get_visible_to_customer(meal_session_id)
        if meal_session is None:
            raise NotFoundError(message=_UNAVAILABLE_MESSAGE)
        items = await self.meal_session_item_repo.list_menu_for_session(meal_session_id)
        return CustomerMealSessionMenuRead(
            **CustomerMealSessionRead.model_validate(meal_session).model_dump(),
            items=[self._to_entry(item) for item in items],
        )

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _to_entry(item: MealSessionItem) -> CustomerMenuEntryRead:
        """可用量最低為 0：第 7 批無法供餐取消可能把備料量調到已售以下（issue #21 規則 6）。

        2-3 有購物車後，再扣除有效保留量。
        """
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
            available_qty=max(0, item.capacity - item.sold_qty),
        )
