# app/repositories/food_item_repo.py
from typing import Literal

from sqlalchemy import Select, and_, asc, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.types import PaginationResult
from app.models.food_item import FoodItem
from app.repositories.base import BaseRepository


class FoodItemRepository(BaseRepository[FoodItem]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FoodItem, db=db)

    def _get_forked_parent_ids(self, user_id: int) -> Select:
        """
        取得「我已經 Fork 過」的來源食物 ID 列表 (Subquery)
        對應舊版: _get_forked_public_ids
        """
        return select(self.model.parent_id).where(self.model.creator_id == user_id, self.model.parent_id.is_not(None))

    def _filter_smart_scope(self, stmt: Select, user_id: int) -> Select:
        """
        Smart Scope (智慧顯示):
        1. 我的私人食物 (is_public=False)
        2. 公開食物 (is_public=True)，但排除掉「我已經 Fork 過」的來源
        """
        forked_subquery = self._get_forked_parent_ids(user_id)
        my_private = and_(self.model.creator_id == user_id, self.model.is_public.is_(False))
        valid_public = and_(self.model.is_public.is_(True), self.model.id.not_in(forked_subquery))

        return stmt.where(or_(my_private, valid_public))

    def _filter_mine_scope(self, stmt: Select, user_id: int) -> Select:
        """
        Mine Scope (只看我的):
        嚴格限制 creator_id 為我。
        並且：如果我自己 Fork 了自己的公開食物，只顯示 Fork 後的私人版，隱藏原本的公開版。
        """
        forked_subquery = self._get_forked_parent_ids(user_id)
        base_condition = self.model.creator_id == user_id
        smart_filter = or_(
            self.model.is_public.is_(False), and_(self.model.is_public.is_(True), self.model.id.not_in(forked_subquery))
        )

        return stmt.where(and_(base_condition, smart_filter))

    def _filter_all_scope(self, stmt: Select, user_id: int) -> Select:
        """
        All Scope (全部):
        顯示所有公開 + 所有我的。不過濾重複 (Fork 關係)。
        """
        return stmt.where(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))

    async def search_foods(  # noqa: PLR0913
        self,
        user_id: int,
        keyword: str | None = None,
        scope: str = "all",
        page: int = 1,
        per_page: int = 20,
        sort_by: str = "updated_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> PaginationResult[FoodItem]:

        stmt = select(self.model)

        if scope == "mine":
            stmt = self._filter_mine_scope(stmt, user_id)
        elif scope == "smart":
            stmt = self._filter_smart_scope(stmt, user_id)
        else:
            stmt = self._filter_all_scope(stmt, user_id)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(or_(self.model.name.ilike(pattern), self.model.brand.ilike(pattern)))

        sort_column = getattr(self.model, sort_by, self.model.updated_at)
        sort_func = desc if order == "desc" else asc
        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),
            sort_func(sort_column),
        )

        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))

        raw_pagination = await self.get_with_pagination_query(stmt, page=page, per_page=per_page)
        return PaginationResult[FoodItem](
            items=raw_pagination["items"],
            total=raw_pagination["total"],
            page=raw_pagination["page"],
            per_page=raw_pagination["per_page"],
            total_pages=raw_pagination["total_pages"],
        )

    async def is_food_exists(self, name: str, brand: str | None, user_id: int) -> bool:
        """檢查名稱與品牌是否重複"""
        stmt = select(self.model.id).where(self.model.name == name, self.model.creator_id == user_id)

        stmt = stmt.where(self.model.brand == brand) if brand else stmt.where(self.model.brand.is_(None))

        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_forked_item(self, user_id: int, original_food_id: int) -> FoodItem | None:
        """
        查詢是否已經 Fork 過該食物

        注意：根據你的業務邏輯，如果使用者改了 Fork 後食物的名字，
        這個查詢依然會因為 original_food_id 找到它，避免重複 Fork。
        這是正確的 Snapshot 行為。
        """
        stmt = select(self.model).where(self.model.creator_id == user_id, self.model.parent_id == original_food_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()
