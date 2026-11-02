from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError
from app.features.restaurant.models import RestaurantSettings
from app.features.restaurant.repositories import RestaurantSettingsRepository
from app.features.restaurant.schemas.restaurant_settings_schema import RestaurantSettingsRead, RestaurantSettingsUpdate

# 設定列由 migration 建立；缺少代表部署未跑完 migration，屬伺服器錯誤而非 404
_MISSING_MESSAGE = "餐廳設定不存在，請確認資料庫 migration 已執行"


class RestaurantSettingsService:
    def __init__(self, session: AsyncSession, restaurant_settings_repo: RestaurantSettingsRepository) -> None:
        self.session = session
        self.restaurant_settings_repo = restaurant_settings_repo

    async def get_settings(self) -> RestaurantSettingsRead:
        return RestaurantSettingsRead.model_validate(await self._get_or_raise())

    async def update_settings(self, obj_in: RestaurantSettingsUpdate) -> RestaurantSettingsRead:
        settings = await self._get_or_raise(for_update=True)
        # 與現有值相同不算修改：不送 UPDATE，updated_at 不變（issue #20 規則 4）
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(settings, k) != v}
        if changes:
            settings = await self.restaurant_settings_repo.update_instance(settings, changes)
            await self.session.commit()
        return RestaurantSettingsRead.model_validate(settings)

    async def _get_or_raise(self, *, for_update: bool = False) -> RestaurantSettings:
        if not (settings := await self.restaurant_settings_repo.get_current(for_update=for_update)):
            raise DatabaseError(message=_MISSING_MESSAGE)
        return settings
