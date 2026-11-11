from collections.abc import Sequence

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.shop.models import Product, ProductCategory
from app.shared.base_repository import BaseRepository


class ProductCategoryRepository(BaseRepository[ProductCategory]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ProductCategory, db=db)

    async def get_active_by_id(self, category_id: int) -> ProductCategory | None:
        """取得啟用中的分類，供商品選用時驗證。"""
        stmt = select(self.model).where(self.model.id == category_id, self.model.is_active.is_(True))
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_all(self, *, include_inactive: bool) -> Sequence[ProductCategory]:
        """列出分類（受限靜態集合，不分頁），依 sort_order、id 排序。"""
        conditions = []
        if not include_inactive:
            conditions.append(self.model.is_active.is_(True))
        stmt = select(self.model).where(*conditions).order_by(self.model.sort_order, self.model.id)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def is_name_taken(self, name: str, *, exclude_id: int | None = None) -> bool:
        """分類名稱（不分大小寫）是否已存在。"""
        conditions = [func.lower(self.model.name) == name.lower()]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    async def is_referenced(self, category_id: int) -> bool:
        """是否仍有商品指向此分類；含已軟刪除的商品，因為外鍵仍然存在。"""
        result = await self.db.execute(select(exists().where(Product.category_id == category_id)))
        return bool(result.scalar())
