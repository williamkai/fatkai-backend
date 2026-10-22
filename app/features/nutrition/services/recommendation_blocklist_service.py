from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.nutrition.models import RecommendationBlocklistEntry
from app.features.nutrition.repositories import FoodItemRepository, RecommendationBlocklistRepository
from app.features.nutrition.schemas.recommendation_blocklist_schema import (
    BlocklistItemRead,
    BlocklistListParams,
)
from app.shared.base_schema import PageData


class RecommendationBlocklistService:
    def __init__(
        self,
        session: AsyncSession,
        blocklist_repo: RecommendationBlocklistRepository,
        food_item_repo: FoodItemRepository,
    ) -> None:
        self.session = session
        self.blocklist_repo = blocklist_repo
        self.food_item_repo = food_item_repo

    async def list_entries(self, user_id: int, params: BlocklistListParams) -> PageData[BlocklistItemRead]:
        """列出目前使用者的黑名單（分頁）。"""
        result = await self.blocklist_repo.list_by_user(user_id, params.page, params.per_page)
        return PageData.from_pagination(result, [self._to_read(entry) for entry in result.items])

    async def add(self, user_id: int, food_item_id: int) -> None:
        """加入黑名單；食物必須是啟用中的 Public 食物，重複加入視為成功。"""
        await self.add_many(user_id, [food_item_id])

    async def add_many(self, user_id: int, food_item_ids: Sequence[int]) -> int:
        """批次加入：全部都必須是啟用中的 Public 食物，否則整批不寫入並回 404；已存在者略過。回傳新增筆數。"""
        found = {food.id for food in await self.food_item_repo.list_public_roots_by_ids(set(food_item_ids))}
        missing = [food_id for food_id in food_item_ids if food_id not in found]
        if missing:
            raise NotFoundError(message=f"找不到可加入黑名單的食物：{', '.join(map(str, missing))}")
        added = await self.blocklist_repo.add_many(user_id, food_item_ids)
        await self.session.commit()
        return added

    async def remove(self, user_id: int, food_item_id: int) -> None:
        """移除黑名單項目；不在黑名單內時回 404。"""
        if await self.blocklist_repo.remove_many(user_id, [food_item_id]) == 0:
            raise NotFoundError(message="此食物不在推薦黑名單內")
        await self.session.commit()

    async def remove_many(self, user_id: int, food_item_ids: Sequence[int]) -> int:
        """批次移除：不在黑名單內者略過（不報錯）。回傳實際移除筆數。"""
        removed = await self.blocklist_repo.remove_many(user_id, food_item_ids)
        await self.session.commit()
        return removed

    @staticmethod
    def _to_read(entry: RecommendationBlocklistEntry) -> BlocklistItemRead:
        food = entry.food_item
        return BlocklistItemRead(
            food_id=food.id,
            name=food.name,
            brand=food.brand,
            image_url=food.image_url,
            category_name=food.category_name,
            blocked_at=entry.created_at,
        )
