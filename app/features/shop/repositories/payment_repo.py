from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import execute_write
from app.features.shop.models import Payment
from app.shared.base_repository import BaseRepository
from app.shared.constants import PaymentStatus


class PaymentRepository(BaseRepository[Payment]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Payment, db=db)

    async def supersede_pending(self, order_id: int) -> None:
        """呼叫端須先鎖住 Order；先 flush，才可新增下一筆 pending Payment。"""
        conditions = [self.model.order_id == order_id, self.model.status == PaymentStatus.PENDING]
        stmt = update(self.model).where(*conditions).values(status=PaymentStatus.SUPERSEDED)
        await execute_write(self.db, stmt)
        await self._save_to_db()
