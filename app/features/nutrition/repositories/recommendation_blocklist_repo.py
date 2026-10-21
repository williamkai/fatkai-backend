from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database.postgres import execute_write
from app.features.nutrition.models import FoodItem, RecommendationBlocklistEntry
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class RecommendationBlocklistRepository(BaseRepository[RecommendationBlocklistEntry]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=RecommendationBlocklistEntry, db=db)

    async def add_many(self, user_id: int, food_item_ids: Sequence[int]) -> int:
        """一次加入多個食物；已存在者略過（冪等，以唯一索引衝突判斷）。回傳實際新增的筆數。"""
        stmt = (
            pg_insert(self.model)
            .values([{"user_id": user_id, "food_item_id": food_id} for food_id in food_item_ids])
            .on_conflict_do_nothing(index_elements=["user_id", "food_item_id"])
        )
        result = await execute_write(self.db, stmt)
        return cast(CursorResult[Any], result).rowcount

    async def remove_many(self, user_id: int, food_item_ids: Sequence[int]) -> int:
        """一次移除多個食物；不在黑名單內者略過。回傳實際刪除的筆數。"""
        stmt = delete(self.model).where(self.model.user_id == user_id, self.model.food_item_id.in_(food_item_ids))
        result = await execute_write(self.db, stmt)
        return cast(CursorResult[Any], result).rowcount

    async def list_by_user(
        self, user_id: int, page: int, per_page: int
    ) -> PaginationResult[RecommendationBlocklistEntry]:
        """列出該使用者的黑名單（最新加入在前），含食物卡所需的圖片與分類。"""
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id, self.model.food_item.has(FoodItem.deleted_at.is_(None)))
            .options(*self._with_food_opts())
            .order_by(self.model.created_at.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    @staticmethod
    def _with_food_opts() -> LoaderOptions:
        """黑名單列表：食物本身（to-one）連同圖片與分類，其餘 relationship 明確不載入。"""
        food = joinedload(RecommendationBlocklistEntry.food_item)
        return (
            food.joinedload(FoodItem.image_file),
            food.joinedload(FoodItem.category),
            food.noload(FoodItem.creator),
            food.noload(FoodItem.last_editor),
            food.noload(FoodItem.parent),
            food.noload(FoodItem.derived_items),
            food.noload(FoodItem.vendor_items),
        )
