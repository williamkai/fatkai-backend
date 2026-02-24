# app/repositories/food_item_repo.py
from typing import Any, Literal

from sqlalchemy import and_, asc, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.food_item import FoodItem
from app.repositories.base import BaseRepository


class FoodItemRepository(BaseRepository[FoodItem]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=FoodItem, db=db)

    # ==========================
    #  內部輔助邏輯 (Private Helpers)
    # ==========================

    def _get_forked_parent_ids(self, user_id: int):
        """
        取得「我已經 Fork 過」的來源食物 ID 列表 (Subquery)
        對應舊版: _get_forked_public_ids
        """
        return select(self.model.parent_id).where(
            self.model.creator_id == user_id,
            self.model.parent_id.is_not(None)
        )

    def _filter_smart_scope(self, stmt, user_id: int):
        """
        Smart Scope (智慧顯示):
        1. 我的私人食物 (is_public=False)
        2. 公開食物 (is_public=True)，但排除掉「我已經 Fork 過」的來源
        """
        forked_subquery = self._get_forked_parent_ids(user_id)

        # 條件 A: 我的私人食物
        my_private = and_(
            self.model.creator_id == user_id,
            self.model.is_public.is_(False)
        )

        # 條件 B: 公開食物，但排除我已經 Fork 的
        valid_public = and_(
            self.model.is_public.is_(True),
            self.model.id.not_in(forked_subquery)
        )

        return stmt.where(or_(my_private, valid_public))

    def _filter_mine_scope(self, stmt, user_id: int):
        """
        Mine Scope (只看我的):
        嚴格限制 creator_id 為我。
        並且：如果我自己 Fork 了自己的公開食物，只顯示 Fork 後的私人版，隱藏原本的公開版。
        """
        forked_subquery = self._get_forked_parent_ids(user_id)

        # 基礎條件：一定是我的
        base_condition = self.model.creator_id == user_id

        # 過濾邏輯：(是私人) OR (是公開 且 沒有被我 Fork 過)
        smart_filter = or_(
            self.model.is_public.is_(False),
            and_(
                self.model.is_public.is_(True),
                self.model.id.not_in(forked_subquery)
            )
        )

        return stmt.where(and_(base_condition, smart_filter))

    def _filter_all_scope(self, stmt, user_id: int):
        """
        All Scope (全部):
        顯示所有公開 + 所有我的。不過濾重複 (Fork 關係)。
        """
        return stmt.where(
            or_(
                self.model.is_public.is_(True),
                self.model.creator_id == user_id
            )
        )

    # ==========================
    #  主搜尋功能
    # ==========================

    async def search_foods(  # noqa: PLR0913
            self,
            user_id: int,
            keyword: str | None = None,
            scope: str = "all",  # 預設改為 all
            page: int = 1,
            per_page: int = 20,
            sort_by: str = "updated_at",
            order: Literal["asc", "desc"] = "desc",
    ) -> dict[str, Any]:

        stmt = select(self.model)

        # 1. Scope 過濾策略 (Strategy Pattern)
        # 這裡直接呼叫對應的方法來修改 stmt
        if scope == "mine":
            stmt = self._filter_mine_scope(stmt, user_id)
        elif scope == "smart":
            stmt = self._filter_smart_scope(stmt, user_id)
        else:  # scope == "all"
            stmt = self._filter_all_scope(stmt, user_id)

        # 2. 關鍵字過濾
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern),
                    self.model.brand.ilike(pattern)
                )
            )

        # 3. 排序邏輯 (移植你的優化邏輯)
        # 規則： "自己的東西" 永遠排在最前面 (Creator Priority)
        # 注意：在 SQL 中 True > False 或 1 > 0 視資料庫而定。
        # 通常我們希望 (creator_id == user_id) 為 True 的排前面 -> desc(True)

        sort_column = getattr(self.model, sort_by, self.model.updated_at)
        sort_func = desc if order == "desc" else asc

        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),  # 🔥 優先顯示自己建立的
            sort_func(sort_column)  # 接著依據使用者選擇排序
        )

        # 額外增加 updated_at 作為最後的穩定排序鍵
        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))

        # 4. 分頁
        return await self.get_with_pagination_query(stmt, page=page, per_page=per_page)

    # ==========================\n    #  查詢輔助\n    # ==========================

    async def is_food_exists(self, name: str, brand: str | None, user_id: int) -> bool:
        """檢查名稱與品牌是否重複"""
        stmt = select(self.model.id).where(
            self.model.name == name,
            self.model.creator_id == user_id
        )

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
        stmt = select(self.model).where(
            self.model.creator_id == user_id,
            self.model.parent_id == original_food_id
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()
