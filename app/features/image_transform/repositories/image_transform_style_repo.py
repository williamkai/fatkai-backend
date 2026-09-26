from collections.abc import Sequence

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.image_transform.models import ImageTransformStyle
from app.shared.base_repository import BaseRepository


class ImageTransformStyleRepository(BaseRepository[ImageTransformStyle]):
    """風格為全站共用設定，不屬於任何使用者，因此不做 owner scope；寫入只開放給管理員。"""

    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ImageTransformStyle, db=db)

    async def list_active(self) -> Sequence[ImageTransformStyle]:
        """一般使用者可選的風格：啟用且未刪除，依排序。"""
        conditions = [self.model.deleted_at.is_(None), self.model.is_active.is_(True)]
        stmt = select(self.model).where(*conditions).order_by(self.model.sort_order, self.model.id)
        return (await self.db.execute(stmt)).scalars().all()

    async def list_not_deleted(self) -> Sequence[ImageTransformStyle]:
        """後台列表：含停用，不含已刪除。"""
        stmt = select(self.model).where(self.model.deleted_at.is_(None)).order_by(self.model.sort_order, self.model.id)
        return (await self.db.execute(stmt)).scalars().all()

    async def get_not_deleted(self, style_id: int, *, active_only: bool = False) -> ImageTransformStyle | None:
        conditions = [self.model.id == style_id, self.model.deleted_at.is_(None)]
        if active_only:
            conditions.append(self.model.is_active.is_(True))
        stmt = select(self.model).where(*conditions)
        return (await self.db.execute(stmt)).scalars().first()

    async def code_exists(self, code: str) -> bool:
        """未刪除的風格中是否已有此 code。"""
        stmt = select(exists().where(self.model.code == code, self.model.deleted_at.is_(None)))
        return bool((await self.db.execute(stmt)).scalar())
