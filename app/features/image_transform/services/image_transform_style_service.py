from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.features.image_transform.model_inventory import ModelInventoryReader
from app.features.image_transform.models import ImageTransformStyle
from app.features.image_transform.repositories import ImageTransformStyleRepository
from app.features.image_transform.schemas.model_inventory_schema import ImageTransformModelInventory
from app.features.image_transform.schemas.style_admin_schema import (
    ImageTransformStyleAdminRead,
    ImageTransformStyleCreate,
    ImageTransformStyleUpdate,
)


class ImageTransformStyleService:
    """後台管理風格；寫入前確認引用的模型檔都在 worker 回報的清單中。"""

    def __init__(self, session: AsyncSession, style_repo: ImageTransformStyleRepository, redis: Redis) -> None:
        self.session = session
        self.style_repo = style_repo
        self.inventory = ModelInventoryReader(redis)

    async def list_styles(self) -> list[ImageTransformStyleAdminRead]:
        styles = await self.style_repo.list_not_deleted()
        return [ImageTransformStyleAdminRead.model_validate(style) for style in styles]

    async def get_model_inventory(self) -> ImageTransformModelInventory:
        return await self.inventory.get()

    async def create_style(self, data: ImageTransformStyleCreate) -> ImageTransformStyleAdminRead:
        if await self.style_repo.code_exists(data.code):
            raise ConflictError(message=f"風格代碼 {data.code} 已存在")
        await self.inventory.ensure_available(data.params)
        style = await self.style_repo.create(data.model_dump())
        await self.session.commit()
        return await self._read(style.id)

    async def update_style(self, style_id: int, data: ImageTransformStyleUpdate) -> ImageTransformStyleAdminRead:
        style = await self._get_or_404(style_id)
        if data.params is not None:
            await self.inventory.ensure_available(data.params)
        await self.style_repo.update_instance(style, data.model_dump(exclude_unset=True))
        await self.session.commit()
        return await self._read(style_id)

    async def delete_style(self, style_id: int) -> bool:
        """軟刪除；既有 Job 仍保留風格關聯與參數快照。"""
        await self._get_or_404(style_id)
        deleted = await self.style_repo.soft_delete(style_id)
        await self.session.commit()
        return deleted

    # ─────────────────────────────────────────────────────────────────────────────
    async def _get_or_404(self, style_id: int) -> ImageTransformStyle:
        style = await self.style_repo.get_not_deleted(style_id)
        if style is None:
            raise NotFoundError(message="找不到該轉換風格")
        return style

    async def _read(self, style_id: int) -> ImageTransformStyleAdminRead:
        """commit 後重新讀取，取得資料庫產生的時間欄位。"""
        return ImageTransformStyleAdminRead.model_validate(await self._get_or_404(style_id))
