from collections.abc import Sequence
from math import ceil
from typing import Any, TypeVar

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base

# 定義泛型變數
ModelType = TypeVar("ModelType", bound=Base)


class BaseRepository[ModelType: Base]:
    """
    [通用 CRUD 倉庫]
    優化：加入 UUID 查詢支援，並強化型別提示
    """

    def __init__(self, model: type[ModelType], db: AsyncSession):
        self.model = model
        self.db = db

    async def get_by_id(self, id: Any) -> ModelType | None:
        stmt = select(self.model).where(self.model.id == id)
        # 🕵️‍♂️ 檢查軟刪除 (建議：如果你的 Model 都有這欄位，可以由 Base Model 繼承，這裡就不用 getattr)
        if hasattr(self.model, "is_deleted"):
            stmt = stmt.where(self.model.is_deleted.is_(False))

        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_uuid(self, uuid: str) -> ModelType | None:
        """
        🔥 [優化] 更安全的 UUID 查詢
        優先查找 model 中定義的 uuid 欄位，避免硬編碼字串
        """
        # 1. 嘗試直接拿 'uuid' 欄位
        target_col = getattr(self.model, "uuid", None)

        # 2. 如果沒有，嘗試拿 'user_uuid' (針對 User 表的特例)
        if target_col is None:
            target_col = getattr(self.model, "user_uuid", None)

        if target_col is None:
            raise ValueError(f"Model {self.model.__name__} 沒有 uuid 或 user_uuid 欄位")

        stmt = select(self.model).where(target_col == uuid)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[ModelType]:
        stmt = select(self.model).offset(skip).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def create(self, obj_in: dict[str, Any]) -> ModelType:
        db_obj = self.model(**obj_in)
        self.db.add(db_obj)
        await self.db.commit()
        await self.db.refresh(db_obj)
        return db_obj

    async def update(self, id: Any, obj_in: dict[str, Any]) -> ModelType | None:
        if not obj_in:
            return await self.get_by_id(id)

        # 🔥 [優化] 使用 execution_options 確保更新後能拿回資料
        # 注意：某些 DB (如 SQLite 舊版) 不支援 RETURNING，這寫法主要針對 Postgres/MySQL
        stmt = (
            update(self.model)
            .where(self.model.id == id)
            .values(**obj_in)
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self.db.commit()

        # 重新撈取以確保拿到最新的 (包含 trigger 或 default 值)
        return await self.get_by_id(id)

    async def delete(self, id: Any) -> bool:
        stmt = delete(self.model).where(self.model.id == id)
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount > 0

    async def get_with_pagination_query(
            self,
            stmt: Select,
            page: int = 1,
            per_page: int = 20
    ) -> dict[str, Any]:
        """保留你的分頁邏輯，這寫得不錯"""
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total_result = await self.db.execute(count_stmt)
        total = total_result.scalar() or 0

        if per_page > 0:
            stmt = stmt.offset((page - 1) * per_page).limit(per_page)

        result = await self.db.execute(stmt)
        items = result.scalars().all()
        pages = ceil(total / per_page) if per_page > 0 else 0

        return {
            "items": items,
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": pages
        }
