from sqlalchemy import ColumnElement, SQLColumnExpression, delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import execute_write
from app.features.shop.models import ProductImage
from app.shared.base_repository import BaseRepository


class ProductImageRepository(BaseRepository[ProductImage]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ProductImage, db=db)

    async def list_file_ids_by_product(self, product_id: int) -> list[int]:
        """取得商品目前圖片的 file_resource_id，依顯示順序排序。"""
        stmt = (
            select(self.model.file_resource_id)
            .where(self.model.product_id == product_id)
            .order_by(self.model.sort_order, self.model.id)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def delete_by_product(self, product_id: int) -> None:
        """移除商品的全部圖片關聯（不刪除檔案本身）。"""
        await execute_write(self.db, delete(self.model).where(self.model.product_id == product_id))

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被商品圖片引用的 file_resource_id 子集（批次 reference projection）。"""
        if not file_ids:
            return set()
        stmt = select(self.model.file_resource_id).where(self.model.file_resource_id.in_(file_ids))
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def save_changes(self, new_items: list[ProductImage] | None = None) -> None:
        """flush 新增的圖片關聯。"""
        await self._save_to_db(new_items if new_items else None)

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """商品圖片是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(ProductImage.file_resource_id == file_id_column)
