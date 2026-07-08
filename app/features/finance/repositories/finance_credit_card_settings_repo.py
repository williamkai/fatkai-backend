from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.models import FinanceCreditCardSettings
from app.features.finance.repositories._loaders import cc_settings_scalar_opts
from app.shared.base_repository import BaseRepository


class FinanceCreditCardSettingsRepository(BaseRepository[FinanceCreditCardSettings]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceCreditCardSettings, db=db)

    async def get_by_account_id(self, account_id: int) -> FinanceCreditCardSettings | None:
        """依信用卡帳戶 ID 取得 1:1 設定。"""
        stmt = (
            select(FinanceCreditCardSettings)
            .where(FinanceCreditCardSettings.account_id == account_id)
            .options(*cc_settings_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def upsert_by_account_id(self, account_id: int, data: dict[str, Any]) -> FinanceCreditCardSettings:
        """建立或更新信用卡設定（1:1）。"""
        existing = await self.get_by_account_id(account_id)
        if existing:
            return await self.update_instance(existing, data)
        return await self.create({**data, "account_id": account_id})
