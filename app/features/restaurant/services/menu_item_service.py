from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.restaurant.constants import MENU_ITEM_NOT_FOUND_MESSAGE
from app.features.restaurant.models import MenuItem
from app.features.restaurant.repositories import MenuItemRepository
from app.features.restaurant.schemas.menu_item_schema import (
    AdminMenuItemListParams,
    MenuItemCreate,
    MenuItemRead,
    MenuItemUpdate,
)
from app.shared.base_schema import PageData

# 前端直接顯示 message，文字固定（issue #16 第 6 節）
_DUPLICATE_NAME_MESSAGE = "已有同名菜色"


class MenuItemService:
    def __init__(self, session: AsyncSession, menu_item_repo: MenuItemRepository) -> None:
        self.session = session
        self.menu_item_repo = menu_item_repo

    async def list_menu_items_for_admin(self, params: AdminMenuItemListParams) -> PageData[MenuItemRead]:
        result = await self.menu_item_repo.list_for_admin(
            keyword=params.keyword or None,
            is_active=params.is_active,
            sort_by=params.sort_by,
            order=params.order,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(result, [MenuItemRead.model_validate(item) for item in result.items])

    async def get_menu_item(self, menu_item_id: int) -> MenuItemRead:
        return MenuItemRead.model_validate(await self._get_or_raise(menu_item_id))

    async def create_menu_item(self, obj_in: MenuItemCreate) -> MenuItemRead:
        if await self.menu_item_repo.is_name_taken(obj_in.name):
            raise ConflictError(message=_DUPLICATE_NAME_MESSAGE)
        with _translate_name_conflict():
            menu_item = await self.menu_item_repo.create(obj_in.model_dump())
        await self.session.commit()
        return MenuItemRead.model_validate(menu_item)

    async def update_menu_item(self, menu_item_id: int, obj_in: MenuItemUpdate) -> MenuItemRead:
        menu_item = await self._get_or_raise(menu_item_id)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(menu_item, k) != v}
        if not changes:
            return MenuItemRead.model_validate(menu_item)
        if "name" in changes and await self.menu_item_repo.is_name_taken(changes["name"], exclude_id=menu_item_id):
            raise ConflictError(message=_DUPLICATE_NAME_MESSAGE)
        with _translate_name_conflict():
            menu_item = await self.menu_item_repo.update_instance(menu_item, changes)
        await self.session.commit()
        return MenuItemRead.model_validate(menu_item)

    async def delete_menu_item(self, menu_item_id: int) -> bool:
        """軟刪除；「仍被訂購餐次使用時拒絕」待餐次備料量 slice 加入（issue #16 規則 6）。"""
        await self._get_or_raise(menu_item_id)
        await self.menu_item_repo.soft_delete(menu_item_id)
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, menu_item_id: int) -> MenuItem:
        if not (menu_item := await self.menu_item_repo.get_read_by_id(menu_item_id)):
            raise NotFoundError(message=MENU_ITEM_NOT_FOUND_MESSAGE)
        return menu_item


@contextmanager
def _translate_name_conflict() -> Iterator[None]:
    """名稱預檢通過後，寫入時仍撞到唯一索引（並行新增或改名）也回 409。"""
    try:
        yield
    except DatabaseError as db_err:
        if isinstance(db_err.__cause__, IntegrityError):
            raise ConflictError(message=_DUPLICATE_NAME_MESSAGE) from db_err
        raise
