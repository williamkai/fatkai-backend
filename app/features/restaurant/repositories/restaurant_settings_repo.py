from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.restaurant.models import RestaurantSettings
from app.features.restaurant.models.restaurant_settings import RESTAURANT_SETTINGS_ID
from app.shared.base_repository import BaseRepository


class RestaurantSettingsRepository(BaseRepository[RestaurantSettings]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=RestaurantSettings, db=db)

    async def get_current(self, *, for_update: bool = False) -> RestaurantSettings | None:
        """讀取唯一一列設定；修改時鎖定並強制重讀，避免以舊值判斷「是否有變動」。"""
        stmt = select(self.model).where(self.model.id == RESTAURANT_SETTINGS_ID)
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()
