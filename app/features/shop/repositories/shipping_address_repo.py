from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.shop.models import ShippingAddress
from app.shared.base_repository import BaseRepository
from app.shared.constants import ConvenienceStoreBrand, ShippingKind
from app.utils.date_utils import now_utc

_ADDRESS_LOCK_NAMESPACE = 73104


class ShippingAddressRepository(BaseRepository[ShippingAddress]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ShippingAddress, db=db)

    async def lock_owner(self, user_id: int) -> None:
        """同一 User 的寫入序列化，亦涵蓋尚無資料時的建立與筆數上限。"""
        await self.db.execute(select(func.pg_advisory_xact_lock(_ADDRESS_LOCK_NAMESPACE, user_id)))

    async def list_owned(
        self,
        user_id: int,
        *,
        kind: ShippingKind | None = None,
        store_brand: ConvenienceStoreBrand | None = None,
    ) -> Sequence[ShippingAddress]:
        conditions = [self.model.user_id == user_id, self.model.deleted_at.is_(None)]
        if kind is not None:
            conditions.append(self.model.kind == kind)
        if store_brand is not None:
            conditions.append(self.model.store_brand == store_brand)
        stmt = (
            select(self.model)
            .where(*conditions)
            .order_by(self.model.is_default.desc(), self.model.created_at.desc(), self.model.id.desc())
        )
        return (await self.db.execute(stmt)).scalars().all()

    async def get_owned(self, user_id: int, address_id: int) -> ShippingAddress | None:
        conditions = [self.model.user_id == user_id, self.model.id == address_id, self.model.deleted_at.is_(None)]
        stmt = select(self.model).where(*conditions).execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def clear_default(self, user_id: int, kind: ShippingKind) -> None:
        conditions = [
            self.model.user_id == user_id,
            self.model.kind == kind,
            self.model.deleted_at.is_(None),
            self.model.is_default.is_(True),
        ]
        stmt = update(self.model).where(*conditions).values(is_default=False, updated_at=now_utc())
        await self.db.execute(stmt)
        await self.db.flush()
