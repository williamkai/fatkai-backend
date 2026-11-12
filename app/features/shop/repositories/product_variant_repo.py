from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database.postgres import execute_write
from app.features.file.models import FileResource
from app.features.shop.models import Product, ProductImage, ProductVariant
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions
from app.utils.date_utils import now_utc


@dataclass(frozen=True, slots=True)
class ProductVariantDisplayRow:
    """規格與其商品、分類及封面；單次查詢供 Cart 顯示。"""

    variant: ProductVariant
    cover_image_url: str | None


class ProductVariantRepository(BaseRepository[ProductVariant]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ProductVariant, db=db)

    async def list_by_product(self, product_id: int) -> list[ProductVariant]:
        """取得商品未刪除的規格，依顯示順序排序。"""
        stmt = (
            select(self.model)
            .where(self.model.product_id == product_id, self.model.deleted_at.is_(None))
            .order_by(self.model.sort_order, self.model.id)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_for_display(self, variant_ids: list[int]) -> list[ProductVariantDisplayRow]:
        """一次查詢既存規格，含已下架或軟刪除者，讓 Cart 標示無法購買；不存在者略過。"""
        cover_url = (
            select(FileResource.url)
            .join(ProductImage, ProductImage.file_resource_id == FileResource.id)
            .where(ProductImage.product_id == self.model.product_id)
            .order_by(ProductImage.sort_order, ProductImage.id)
            .limit(1)
            .correlate(self.model)
            .scalar_subquery()
        )
        conditions = [self.model.id.in_(variant_ids)]
        stmt = (
            select(self.model, cover_url)
            .where(*conditions)
            .options(*self._product_category_opts())
            .order_by(self.model.id)
        )
        result = await self.db.execute(stmt)
        return [ProductVariantDisplayRow(variant=variant, cover_image_url=url) for variant, url in result.tuples()]

    async def soft_delete_by_ids(self, variant_ids: set[int]) -> None:
        """批次軟刪除規格。規格會被訂單明細指向，因此不做實體刪除。"""
        if not variant_ids:
            return
        now = now_utc()
        stmt = update(self.model).where(self.model.id.in_(variant_ids)).values(deleted_at=now, updated_at=now)
        await execute_write(self.db, stmt)

    async def save_changes(self, new_items: list[ProductVariant] | None = None) -> None:
        """flush 新增的規格與已載入規格的變更。"""
        await self._save_to_db(new_items if new_items else None)

    @staticmethod
    def _product_category_opts() -> LoaderOptions:
        return (joinedload(ProductVariant.product).joinedload(Product.category),)
