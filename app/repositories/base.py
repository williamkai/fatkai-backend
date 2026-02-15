from collections.abc import Sequence
from math import ceil
from typing import Any, TypeVar

from sqlalchemy import delete, func, select, update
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
        """透過 Primary Key (ID) 查詢"""
        query = select(self.model).where(self.model.id == id)
        result = await self.db.execute(query)
        return result.scalars().first()

    async def get_by_uuid(self, uuid: str) -> ModelType | None:
        """
        🔥 [優化] 通用 UUID 查詢
        只要你的 Model 有 uuid 欄位，這個方法就會自動生效
        """
        # 這裡用 getattr 避免靜態檢查報錯，或者你可以確保所有 Model 都有 uuid
        if not hasattr(self.model, "uuid"):
            return None

        query = select(self.model).where(self.model.uuid == uuid)
        result = await self.db.execute(query)
        return result.scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[ModelType]:
        query = select(self.model).offset(skip).limit(limit)
        result = await self.db.execute(query)
        return result.scalars().all()

    async def get_with_pagination(
            self,
            page: int = 1,
            size: int = 20,
            **filters  # 讓你傳入過濾條件
    ) -> dict[str, Any]:
        """
        通用分頁查詢，回傳符合 PageData 結構的字典
        """
        # 1. 建構基礎查詢
        query = select(self.model)

        # 簡單過濾 (例如: is_active=True)
        for key, value in filters.items():
            if hasattr(self.model, key) and value is not None:
                query = query.where(getattr(self.model, key) == value)

        # 2. 計算總筆數 (Count) - 使用 func.count()
        # 這是 SQLAlchemy 2.0 的標準寫法，不能用 query.count()
        count_query = select(func.count()).select_from(query.subquery())
        total_result = await self.db.execute(count_query)
        total = total_result.scalar() or 0

        # 3. 查詢該頁資料
        if size > 0:
            query = query.offset((page - 1) * size).limit(size)

        result = await self.db.execute(query)
        items = result.scalars().all()

        # 4. 計算總頁數
        pages = ceil(total / size) if size > 0 else 0

        # 回傳字典，這可以直接餵給 Schema
        return {
            "items": items,
            "total": total,
            "page": page,
            "size": size,
            "pages": pages
        }

    async def create(self, obj_in: dict[str, Any]) -> ModelType:
        db_obj = self.model(**obj_in)
        self.db.add(db_obj)
        await self.db.commit()
        await self.db.refresh(db_obj)
        return db_obj

    async def update(self, id: Any, obj_in: dict[str, Any]) -> ModelType | None:
        # 使用 execute(stmt) 方式更新
        if not obj_in:  # Guard Clause: 如果沒有要更新的欄位，直接回傳當前物件
            return await self.get_by_id(id)
        stmt = (
            update(self.model)
            .where(self.model.id == id)
            .values(**obj_in)
            .returning(self.model)
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.scalars().first()

    async def delete(self, id: Any) -> bool:
        stmt = delete(self.model).where(self.model.id == id)
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount > 0
