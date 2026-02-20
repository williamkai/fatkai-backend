# app/repositories/food_item_repo.py
from typing import Any

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.food_item import FoodItem
from app.repositories.base import BaseRepository


class FoodItemRepository(BaseRepository[FoodItem]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=FoodItem, db=db)

    # ==========================\n    #  搜尋策略 (Smart Scope)\n    # ==========================

    def _filter_smart_scope(self, query, user_id: int):
        """Smart Scope 過濾邏輯 (保留在 Repo，因為這是 SQL 組裝邏輯)"""
        forked_subquery = select(self.model.parent_id).where(
            self.model.creator_id == user_id,
            self.model.parent_id.is_not(None)
        )
        my_foods = self.model.creator_id == user_id
        valid_public = and_(
            self.model.is_public.is_(True),
            self.model.id.not_in(forked_subquery)
        )
        return query.where(or_(my_foods, valid_public))

    async def search_foods(
            self,
            user_id: int,
            keyword: str | None = None,
            scope: str = "smart",
            page: int = 1,
            size: int = 20
    ) -> dict[str, Any]:
        stmt = select(self.model)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern),
                    self.model.brand.ilike(pattern)
                )
            )

        if scope == "mine":
            stmt = stmt.where(self.model.creator_id == user_id)
        elif scope == "all":
            stmt = stmt.where(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))
        else:  # default smart
            stmt = self._filter_smart_scope(stmt, user_id)

        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),
            desc(self.model.updated_at)
        )

        return await self.get_with_pagination_query(stmt, page, size)

    # ==========================\n    #  查詢輔助\n    # ==========================

    async def is_food_exists(self, name: str, brand: str | None, user_id: int) -> bool:
        """檢查名稱與品牌是否重複"""
        stmt = select(self.model.id).where(
            self.model.name == name,
            self.model.creator_id == user_id
        )
        if brand:
            stmt = stmt.where(self.model.brand == brand)
        else:
            stmt = stmt.where(self.model.brand.is_(None))

        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_forked_item(self, user_id: int, original_food_id: int) -> FoodItem | None:
        """
        查詢是否已經 Fork 過該食物

        注意：根據你的業務邏輯，如果使用者改了 Fork 後食物的名字，
        這個查詢依然會因為 original_food_id 找到它，避免重複 Fork。
        這是正確的 Snapshot 行為。
        """
        stmt = select(self.model).where(
            self.model.user_id == user_id,
            self.model.original_food_id == original_food_id
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()
