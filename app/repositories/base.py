from collections.abc import Sequence
from math import ceil
from typing import Any

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.database.base import Base
from app.database.session import save_to_db


class BaseRepository[ModelType: Base]:
    def __init__(self, model: type[ModelType], db: AsyncSession):
        self.model = model
        self.db = db

    async def _save_to_db(self, instances: Any = None) -> None:
        """統一 flush 入口，commit 決策交由 Service 層或 get_db() 管理。"""
        await save_to_db(self.db, instances=instances)

    async def refresh(self, instance: ModelType) -> None:
        """重新從資料庫載入物件狀態，避免 Service 層直接存取 self.db。"""
        await self.db.refresh(instance)

    async def get_by_id(self, id: Any) -> ModelType | None:
        stmt = select(self.model).where(self.model.id == id)
        # 修正：統一使用 deleted_at 判斷軟刪除，不再使用 is_deleted 布林欄位
        if hasattr(self.model, "deleted_at"):
            stmt = stmt.where(self.model.deleted_at.is_(None))
        return (await self.db.execute(stmt)).scalars().first()

    async def get_by_uuid(self, uuid: str) -> ModelType | None:
        target = next((getattr(self.model, col) for col in ("uuid", "user_uuid") if hasattr(self.model, col)), None)
        if target is None:
            raise exc.DatabaseError(message=f"模型 {self.model.__name__} 尚未定義 UUID 識別欄位")

        stmt = select(self.model).where(target == uuid)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[ModelType]:
        stmt = select(self.model)

        if hasattr(self.model, "deleted_at"):
            stmt = stmt.where(self.model.deleted_at.is_(None))

        stmt = stmt.offset(skip).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def create(self, obj_in: dict[str, Any], use_flush: bool = True) -> ModelType:
        # use_flush 保留供向後相容，行為統一為 flush（commit 由上層管理）
        db_obj = self.model(**obj_in)
        await self._save_to_db(instances=db_obj)
        await self.db.refresh(db_obj)
        return db_obj

    async def update(self, id: Any, obj_in: dict[str, Any], use_flush: bool = True) -> ModelType | None:
        # use_flush 保留供向後相容，行為統一為 flush
        if not obj_in:
            return await self.get_by_id(id)

        stmt = (
            update(self.model)
            .where(self.model.id == id)
            .values(**obj_in)
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self._save_to_db()

        return await self.get_by_id(id)

    async def delete(self, id: Any, use_flush: bool = True) -> bool:
        # use_flush 保留供向後相容，行為統一為 flush
        stmt = delete(self.model).where(self.model.id == id)
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return result.rowcount > 0

    async def get_with_pagination_query(self, stmt: Select, page: int = 1, per_page: int = 20) -> dict[str, Any]:
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total_result = await self.db.execute(count_stmt)
        total = total_result.scalar() or 0

        if per_page > 0:
            stmt = stmt.offset((page - 1) * per_page).limit(per_page)

        result = await self.db.execute(stmt)
        items = result.scalars().all()
        total_pages = ceil(total / per_page) if per_page > 0 else 0

        return {"items": items, "total": total, "page": page, "per_page": per_page, "total_pages": total_pages}
