from typing import Literal

from sqlalchemy import ColumnElement, asc, desc, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.restaurant.models import MenuItem
from app.shared.base_repository import BaseRepository
from app.shared.catalog_search import keyword_filter
from app.shared.types import PaginationResult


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
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def is_name_taken(self, name: str, *, exclude_id: int | None = None) -> bool:
        """未刪除的 Menu Item 是否已有同名（與唯一索引一樣用 PostgreSQL lower() 比對）。"""
        conditions = [func.lower(self.model.name) == func.lower(name), self.model.deleted_at.is_(None)]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())
