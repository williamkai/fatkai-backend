from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import execute_write
from app.features.shop.models import ProductVariant
from app.shared.base_repository import BaseRepository
from app.utils.date_utils import now_utc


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
