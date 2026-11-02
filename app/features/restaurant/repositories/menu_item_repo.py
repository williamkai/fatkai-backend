from typing import Literal

from sqlalchemy import ColumnElement, SQLColumnExpression, asc, desc, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.restaurant.models import MenuItem
from app.shared.base_repository import BaseRepository
from app.shared.catalog_search import keyword_filter
from app.shared.types import LoaderOptions, PaginationResult


class MenuItemRepository(BaseRepository[MenuItem]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=MenuItem, db=db)

    async def list_for_admin(  # noqa: PLR0913
        self,
        *,
        keyword: str | None,
        is_active: bool | None,
        sort_by: Literal["updated_at", "name", "price"],
        order: Literal["asc", "desc"],
        page: int,
        per_page: int,
    ) -> PaginationResult[MenuItem]:
        """後臺列表：排除已刪除，可依名稱關鍵字與啟用狀態篩選；同值時依 id 同方向排序。"""
        conditions: list[ColumnElement[bool]] = [self.model.deleted_at.is_(None)]
        if keyword:
            conditions.append(keyword_filter([self.model.name], keyword))
        if is_active is not None:
            conditions.append(self.model.is_active.is_(is_active))
        direction = desc if order == "desc" else asc
        stmt = (
            select(self.model)
            .where(*conditions)
            .order_by(direction(getattr(self.model, sort_by)), direction(self.model.id))
            .options(*self._read_opts())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_read_by_id(self, menu_item_id: int) -> MenuItem | None:
        """讀取未刪除的 Menu Item，並載入 MenuItemRead 需要的代表圖片。"""
        stmt = (
            select(self.model)
            .where(self.model.id == menu_item_id, self.model.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def get_by_id_for_update(self, menu_item_id: int) -> MenuItem | None:
        """鎖定未刪除的 Menu Item 並強制重讀最新 scalar state；換圖只需要 image_file_id，不載入圖片。"""
        stmt = (
            select(self.model)
            .where(self.model.id == menu_item_id, self.model.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
            .options(*self._scalar_opts())
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被菜色代表圖引用的 image_file_id 子集（批次 reference projection）；已軟刪除的菜色也算引用。"""
        if not file_ids:
            return set()
        stmt = select(self.model.image_file_id).where(
            self.model.image_file_id.in_(file_ids),
            self.model.image_file_id.is_not(None),
        )
        result = await self.db.execute(stmt)
        return {row for row in result.scalars().all() if row is not None}

    async def is_name_taken(self, name: str, *, exclude_id: int | None = None) -> bool:
        """未刪除的 Menu Item 是否已有同名（與唯一索引一樣用 PostgreSQL lower() 比對）。"""
        conditions = [func.lower(self.model.name) == func.lower(name), self.model.deleted_at.is_(None)]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """菜色代表圖是否引用該 FileResource.id 的 EXISTS 條件；已軟刪除的菜色也算引用（issue #17 規則 7）。"""
        return exists().where(MenuItem.image_file_id == file_id_column)

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> LoaderOptions:
        """MenuItemRead 需要代表圖片網址（to-one）。"""
        return (joinedload(MenuItem.image_file),)

    @staticmethod
    def _scalar_opts() -> LoaderOptions:
        """不載入任何 relationship。"""
        return (noload(MenuItem.image_file),)
