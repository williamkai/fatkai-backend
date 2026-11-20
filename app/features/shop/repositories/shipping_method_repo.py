from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.shop.models import ShippingMethod
from app.shared.base_repository import BaseRepository


class ShippingMethodRepository(BaseRepository[ShippingMethod]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ShippingMethod, db=db)

    async def list_all(self, *, include_inactive: bool) -> Sequence[ShippingMethod]:
        """Admin 維護的靜態集合，不分頁。"""
        conditions = [self.model.deleted_at.is_(None)]
        if not include_inactive:
            conditions.append(self.model.is_active.is_(True))
        stmt = select(self.model).where(*conditions).order_by(self.model.sort_order, self.model.id)
        return (await self.db.execute(stmt)).scalars().all()

    async def get_for_update(self, method_id: int) -> ShippingMethod | None:
        conditions = [self.model.id == method_id, self.model.deleted_at.is_(None)]
        stmt = select(self.model).where(*conditions).with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalar_one_or_none()
