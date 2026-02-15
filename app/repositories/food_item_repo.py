from typing import Any, Sequence
from math import ceil

from sqlalchemy import select, or_, and_, desc, asc, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.food_item import FoodItem  # <--- Model 在這裡引入
from app.repositories.base import BaseRepository


class FoodItemRepository(BaseRepository[FoodItem]):
    def __init__(self, db: AsyncSession):
        # 🔥 修改點：直接在這裡綁定 FoodItem Model
        super().__init__(model=FoodItem, db=db)

    # ==========================
    #  搜尋策略 (Smart Scope)
    # ==========================

    def _filter_smart_scope(self, query, user_id: int):
        """Smart Scope 過濾邏輯"""
        forked_subquery = select(self.model.original_food_id).where(
            self.model.user_id == user_id,
            self.model.original_food_id.is_not(None)
        )
        my_foods = self.model.user_id == user_id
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
            stmt = stmt.where(self.model.user_id == user_id)
        elif scope == "all":
            stmt = stmt.where(or_(self.model.is_public.is_(True), self.model.user_id == user_id))
        else:  # default smart
            stmt = self._filter_smart_scope(stmt, user_id)

        stmt = stmt.order_by(
            desc(self.model.user_id == user_id),
            desc(self.model.updated_at)
        )

        return await self.get_with_pagination_query(stmt, page, size)

    # ==========================
    #  業務邏輯 (Fork & Check)
    # ==========================

    async def is_food_exists(self, name: str, brand: str | None, user_id: int) -> bool:
        stmt = select(self.model.id).where(
            self.model.name == name,
            self.model.user_id == user_id
        )
        if brand:
            stmt = stmt.where(self.model.brand == brand)
        else:
            stmt = stmt.where(self.model.brand.is_(None))

        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_my_fork_or_create(self, user_id: int, original_food: FoodItem) -> FoodItem:
        # 1. 如果是自己的食物，直接回傳
        if original_food.user_id == user_id:
            return original_food

        # 2. 檢查是否已經 Fork 過 (避免重複 Fork)
        stmt = select(self.model).where(
            self.model.user_id == user_id,
            self.model.original_food_id == original_food.id
        )
        result = await self.db.execute(stmt)
        existing_fork = result.scalars().first()

        if existing_fork:
            return existing_fork

        # 3. 動態複製欄位 (Dynamic Copy)
        # 定義不需要複製的系統欄位 & 關聯欄位
        exclude_fields = {
            "id",
            "user_id",
            "created_at",
            "updated_at",
            "original_food_id",
            "is_public",
            "last_editor_id",
            "_sa_instance_state", # SQLAlchemy 的內部狀態
            "creator", # 關聯物件
            "last_editor", # 關聯物件
            "images" # 關聯物件
        }

        # 從原始物件的 __dict__ 複製資料，並過濾掉上述欄位
        food_data = {
            k: v for k, v in original_food.__dict__.items()
            if k not in exclude_fields and not k.startswith("_")
        }

        # 4. 覆蓋關鍵欄位 (Override)
        food_data.update({
            "user_id": user_id,
            "last_editor_id": user_id,
            "original_food_id": original_food.id,
            "is_public": False  # Fork 出來的預設為私有
        })

        # 5. 建立新物件
        new_fork = self.model(**food_data)

        self.db.add(new_fork)
        await self.db.commit()
        await self.db.refresh(new_fork)
        return new_fork