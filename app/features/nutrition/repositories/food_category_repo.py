from collections.abc import Sequence

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import execute_write
from app.features.nutrition.models import FoodCategory, FoodItem
from app.shared.base_repository import BaseRepository
from app.utils.date_utils import now_utc


class FoodCategoryRepository(BaseRepository[FoodCategory]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FoodCategory, db=db)

    async def get_active_by_id(self, category_id: int) -> FoodCategory | None:
        """取得未刪除且啟用中的分類，供食物選用時驗證。"""
        stmt = select(self.model).where(
            self.model.id == category_id,
            self.model.is_active.is_(True),
            self.model.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_active_by_code(self, code: str) -> FoodCategory | None:
        """依穩定代碼取得啟用中的分類，供匯入指定分類。"""
        stmt = select(self.model).where(
            self.model.code == code,
            self.model.is_active.is_(True),
            self.model.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_all(self, *, include_inactive: bool) -> Sequence[FoodCategory]:
        """列出分類（受限靜態集合，不分頁），依 sort_order、id 排序。"""
        conditions = [self.model.deleted_at.is_(None)]
        if not include_inactive:
            conditions.append(self.model.is_active.is_(True))
        stmt = select(self.model).where(*conditions).order_by(self.model.sort_order, self.model.id)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def is_name_taken(self, name: str, *, exclude_id: int | None = None) -> bool:
        """未刪除分類名稱（不分大小寫）是否已存在。"""
        conditions = [func.lower(self.model.name) == name.lower(), self.model.deleted_at.is_(None)]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    async def is_code_taken(self, code: str, *, exclude_id: int | None = None) -> bool:
        """代碼是否已存在；含已刪除列，因為 code 在資料表為全域唯一。"""
        conditions = [self.model.code == code]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    async def touch_foods(self, category_id: int) -> None:
        """分類改名後，推進該分類下所有食物的 updated_at，讓 PWA 本地鏡像重新取得新的分類名稱。"""
        stmt = update(FoodItem).where(FoodItem.category_id == category_id).values(updated_at=now_utc())
        await execute_write(self.db, stmt)

    async def is_referenced(self, category_id: int) -> bool:
        """是否仍有未刪除的 FoodItem 使用此分類。"""
        stmt = select(exists().where(FoodItem.category_id == category_id, FoodItem.deleted_at.is_(None)))
        result = await self.db.execute(stmt)
        return bool(result.scalar())
