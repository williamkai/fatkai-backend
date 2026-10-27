from typing import Any

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.models import FinanceCreditCardSettings
from app.shared.base_repository import BaseRepository


class FinanceCreditCardSettingsRepository(BaseRepository[FinanceCreditCardSettings]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceCreditCardSettings, db=db)

    async def upsert_by_account_id(self, account_id: int, data: dict[str, Any]) -> FinanceCreditCardSettings:
        """以account_id UNIQUE原子建立或更新1:1信用卡設定。"""
        update_data = {**data, "updated_at": func.now()}
        stmt = (
            insert(FinanceCreditCardSettings)
            .values(**data, account_id=account_id)
            .on_conflict_do_update(
                index_elements=[FinanceCreditCardSettings.account_id],
                set_=update_data,
            )
            .returning(FinanceCreditCardSettings)
        )
        result = await self.db.scalars(stmt, execution_options={"populate_existing": True})
        await self.db.flush()
        return result.one()

    async def delete_by_account_id(self, account_id: int) -> None:
        """依帳戶 ID 刪除信用卡設定。"""
        stmt = delete(FinanceCreditCardSettings).where(FinanceCreditCardSettings.account_id == account_id)
        await self.db.execute(stmt)
        await self.db.flush()
