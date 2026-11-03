from collections.abc import Sequence
from datetime import date

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.features.restaurant.models import MealSession, MealSessionItem, MenuItem
from app.shared.base_repository import BaseRepository
from app.shared.constants import MealSessionStatus
from app.shared.types import LoaderOptions


class MealSessionItemRepository(BaseRepository[MealSessionItem]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=MealSessionItem, db=db)

    async def list_for_session(self, meal_session_id: int) -> Sequence[MealSessionItem]:
        stmt = (
            select(self.model)
            .where(self.model.meal_session_id == meal_session_id)
            .order_by(self.model.id.asc())
            .options(*self._read_opts())
        )
        return (await self.db.execute(stmt)).scalars().all()

    async def list_menu_for_session(self, meal_session_id: int) -> Sequence[MealSessionItem]:
        """顧客菜單：排除已刪除的 Menu Item，順序與後臺列表相同（issue #21 規則 5）。"""
        stmt = (
            select(self.model)
            .join(self.model.menu_item)
            .where(self.model.meal_session_id == meal_session_id, MenuItem.deleted_at.is_(None))
            .order_by(self.model.id.asc())
            .options(*self._menu_opts())
        )
        return (await self.db.execute(stmt)).scalars().all()

    async def get_read_by_id(self, meal_session_id: int, meal_session_item_id: int) -> MealSessionItem | None:
        """組寫入後的回應；強制重讀，避免 MenuItemRepository 鎖定查詢 noload 的圖片殘留在 identity map。"""
        stmt = (
            select(self.model)
            .where(self.model.meal_session_id == meal_session_id, self.model.id == meal_session_item_id)
            .options(*self._read_opts())
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def get_by_id_for_update(self, meal_session_id: int, meal_session_item_id: int) -> MealSessionItem | None:
        stmt = (
            select(self.model)
            .where(self.model.meal_session_id == meal_session_id, self.model.id == meal_session_item_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def get_customer_item_for_update(
        self, meal_session_id: int, meal_session_item_id: int
    ) -> MealSessionItem | None:
        """只鎖定備料量，已刪除的 Menu Item 與不存在的菜色相同。"""
        conditions = [
            self.model.meal_session_id == meal_session_id,
            self.model.id == meal_session_item_id,
            MenuItem.deleted_at.is_(None),
        ]
        stmt = (
            select(self.model)
            .join(self.model.menu_item)
            .where(*conditions)
            .with_for_update(of=MealSessionItem)
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def exists_for_menu_item(self, meal_session_id: int, menu_item_id: int) -> bool:
        stmt = select(
            exists().where(self.model.meal_session_id == meal_session_id, self.model.menu_item_id == menu_item_id)
        )
        return bool((await self.db.execute(stmt)).scalar())

    async def count_for_session(self, meal_session_id: int) -> int:
        stmt = select(func.count()).select_from(self.model).where(self.model.meal_session_id == meal_session_id)
        return int((await self.db.execute(stmt)).scalar_one())

    async def has_open_item(self, meal_session_id: int) -> bool:
        """已刪除的 Menu Item 不算，否則餐次發布後顧客菜單可能一道菜都沒有（issue #21 規則 8）。"""
        stmt = select(
            exists().where(
                self.model.meal_session_id == meal_session_id,
                self.model.is_open_for_new.is_(True),
                self.model.menu_item_id == MenuItem.id,
                MenuItem.deleted_at.is_(None),
            )
        )
        return bool((await self.db.execute(stmt)).scalar())

    async def is_menu_item_in_upcoming_session(self, menu_item_id: int, *, today: date) -> bool:
        """供餐日為今天或之後、未取消且未刪除的訂購餐次是否仍使用此 Menu Item（issue #19 規則 7）。"""
        stmt = select(
            exists().where(
                self.model.menu_item_id == menu_item_id,
                self.model.meal_session_id == MealSession.id,
                MealSession.service_date >= today,
                MealSession.status != MealSessionStatus.CANCELLED,
                MealSession.deleted_at.is_(None),
            )
        )
        return bool((await self.db.execute(stmt)).scalar())

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        """MealSessionItemRead 需要 Menu Item 摘要與代表圖片網址（都是 to-one）。"""
        return (joinedload(MealSessionItem.menu_item, innerjoin=True).joinedload(MenuItem.image_file),)

    @staticmethod
    def _menu_opts() -> LoaderOptions:
        """顧客菜單已手寫 JOIN Menu Item 來排除已刪除者，由該 JOIN 填入；代表圖片另以 joinedload 載入。"""
        return (contains_eager(MealSessionItem.menu_item).joinedload(MenuItem.image_file),)
