from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.restaurant.constants import (
    MEAL_SESSION_CANCELLED_MESSAGE,
    MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE,
    MEAL_SESSION_NOT_FOUND_MESSAGE,
    MENU_ITEM_NOT_FOUND_MESSAGE,
)
from app.features.restaurant.models import MealSession, MealSessionItem
from app.features.restaurant.repositories import (
    CartRepository,
    MealSessionItemRepository,
    MealSessionRepository,
    MenuItemRepository,
)
from app.features.restaurant.schemas.meal_session_item_schema import (
    MealSessionItemCreate,
    MealSessionItemRead,
    MealSessionItemUpdate,
    MenuItemBriefRead,
)
from app.shared.constants import MealSessionStatus
from app.utils.date_utils import now_utc

_MAX_ITEMS = 50
_INACTIVE_MESSAGE = "此菜色已停用，不能加入訂購餐次"
_DUPLICATE_MESSAGE = "這道菜色已在此訂購餐次中"
_LIMIT_MESSAGE = "每個訂購餐次最多 50 道菜色"
_CAPACITY_MESSAGE = "備料量不能低於已售出與保留中的份數"
_SOLD_MESSAGE = "已有人購買或保留的菜色不能移除，請改為停止新增"


class MealSessionItemService:
    def __init__(
        self,
        session: AsyncSession,
        meal_session_repo: MealSessionRepository,
        menu_item_repo: MenuItemRepository,
        meal_session_item_repo: MealSessionItemRepository,
        cart_repo: CartRepository,
    ) -> None:
        self.session = session
        self.meal_session_repo = meal_session_repo
        self.menu_item_repo = menu_item_repo
        self.meal_session_item_repo = meal_session_item_repo
        self.cart_repo = cart_repo

    async def list_meal_session_items(self, meal_session_id: int) -> list[MealSessionItemRead]:
        await self._get_session_or_raise(meal_session_id)
        items = await self.meal_session_item_repo.list_for_session(meal_session_id)
        reserved = await self.cart_repo.reserved_by_session(meal_session_id, now_utc())
        return [self._to_read(item, reserved.get(item.id, 0)) for item in items]

    async def add_meal_session_item(self, meal_session_id: int, obj_in: MealSessionItemCreate) -> MealSessionItemRead:
        meal_session = await self._get_session_or_raise(meal_session_id, for_update=True)
        self._ensure_not_cancelled(meal_session)
        menu_item = await self.menu_item_repo.get_by_id_for_update(obj_in.menu_item_id)
        if not menu_item:
            raise NotFoundError(message=MENU_ITEM_NOT_FOUND_MESSAGE)
        if not menu_item.is_active:
            raise ConflictError(message=_INACTIVE_MESSAGE)
        if await self.meal_session_item_repo.exists_for_menu_item(meal_session_id, obj_in.menu_item_id):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        if await self.meal_session_item_repo.count_for_session(meal_session_id) >= _MAX_ITEMS:
            raise ConflictError(message=_LIMIT_MESSAGE)
        with _translate_duplicate_conflict():
            item = await self.meal_session_item_repo.create(obj_in.model_dump() | {"meal_session_id": meal_session_id})
        item_id = item.id
        await self.session.commit()
        return await self._read_or_raise(meal_session_id, item_id)

    async def update_meal_session_item(
        self, meal_session_id: int, meal_session_item_id: int, obj_in: MealSessionItemUpdate
    ) -> MealSessionItemRead:
        meal_session = await self._get_session_or_raise(meal_session_id, for_update=True)
        item = await self._get_item_for_update(meal_session_id, meal_session_item_id)
        self._ensure_not_cancelled(meal_session)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(item, k) != v}
        if not changes:
            return await self._read_or_raise(meal_session_id, meal_session_item_id)
        capacity = changes.get("capacity")
        if capacity is not None and capacity < item.capacity:
            reserved = await self.cart_repo.reserved_for_item(item.id, now_utc())
            if capacity < item.sold_qty + reserved:
                raise ConflictError(message=_CAPACITY_MESSAGE)
        await self.meal_session_item_repo.update_instance(item, changes)
        await self.session.commit()
        return await self._read_or_raise(meal_session_id, meal_session_item_id)

    async def remove_meal_session_item(self, meal_session_id: int, meal_session_item_id: int) -> bool:
        meal_session = await self._get_session_or_raise(meal_session_id, for_update=True)
        item = await self._get_item_for_update(meal_session_id, meal_session_item_id)
        self._ensure_not_cancelled(meal_session)
        reserved = await self.cart_repo.reserved_for_item(item.id, now_utc())
        if item.sold_qty > 0 or reserved > 0:
            raise ConflictError(message=_SOLD_MESSAGE)
        await self.meal_session_item_repo.delete(meal_session_item_id)
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_session_or_raise(self, meal_session_id: int, *, for_update: bool = False) -> MealSession:
        read = self.meal_session_repo.get_by_id_for_update if for_update else self.meal_session_repo.get_by_id
        if not (meal_session := await read(meal_session_id)):
            raise NotFoundError(message=MEAL_SESSION_NOT_FOUND_MESSAGE)
        return meal_session

    async def _get_item_for_update(self, meal_session_id: int, meal_session_item_id: int) -> MealSessionItem:
        item = await self.meal_session_item_repo.get_by_id_for_update(meal_session_id, meal_session_item_id)
        if not item:
            raise NotFoundError(message=MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE)
        return item

    async def _read_or_raise(self, meal_session_id: int, meal_session_item_id: int) -> MealSessionItemRead:
        item = await self.meal_session_item_repo.get_read_by_id(meal_session_id, meal_session_item_id)
        if not item:
            raise NotFoundError(message=MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE)
        reserved = await self.cart_repo.reserved_for_item(item.id, now_utc())
        return self._to_read(item, reserved)

    @staticmethod
    def _to_read(item: MealSessionItem, reserved_qty: int) -> MealSessionItemRead:
        return MealSessionItemRead(
            id=item.id,
            meal_session_id=item.meal_session_id,
            menu_item=MenuItemBriefRead.model_validate(item.menu_item),
            capacity=item.capacity,
            sold_qty=item.sold_qty,
            reserved_qty=reserved_qty,
            is_open_for_new=item.is_open_for_new,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )

    @staticmethod
    def _ensure_not_cancelled(meal_session: MealSession) -> None:
        if meal_session.status == MealSessionStatus.CANCELLED:
            raise ConflictError(message=MEAL_SESSION_CANCELLED_MESSAGE)


@contextmanager
def _translate_duplicate_conflict() -> Iterator[None]:
    """預檢通過後撞到唯一約束時仍回傳相同的 409。"""
    try:
        yield
    except DatabaseError as db_err:
        if isinstance(db_err.__cause__, IntegrityError):
            raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
        raise
