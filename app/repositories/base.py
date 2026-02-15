from collections.abc import Sequence
from math import ceil
from typing import Any, TypeVar

from sqlalchemy import delete, func, select, update, Select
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

        # 🕵️‍♂️ 檢查是否有軟刪除欄位
        if hasattr(self.model, "is_deleted"):
            stmt = stmt.where(self.model.is_deleted.is_(False))

        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_uuid(self, uuid: str) -> ModelType | None:
        """
        🔥 [優化] 通用 UUID 查詢
        只要你的 Model 有 uuid 欄位，這個方法就會自動生效
        """
        # 這裡用 getattr 避免靜態檢查報錯，或者你可以確保所有 Model 都有 uuid
        # 優先檢查是否有名為 "uuid" 的欄位
        if hasattr(self.model, "uuid"):
            target_col = self.model.uuid
        # 其次檢查是否有名為 "user_uuid" 的欄位 (針對 User 特化，或乾脆統一欄位名)
        elif hasattr(self.model, "user_uuid"):
            target_col = self.model.user_uuid
        else:
            return None  # 或拋出開發錯誤

        stmt = select(self.model).where(target_col == uuid)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[ModelType]:
        query = select(self.model).offset(skip).limit(limit)
        result = await self.db.execute(query)
        return result.scalars().all()

    async def get_with_pagination_query(
            self,
            stmt: Select,
            page: int = 1,
            size: int = 20
    ) -> dict[str, Any]:
        """
        [優化] 支援傳入複雜 SQLAlchemy Select 語句的分頁查詢
        """
        # 1. 計算總數 (Count)
        # 用 subquery 包起來算 count 比較安全 (支援 group by 等複雜語句)
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total_result = await self.db.execute(count_stmt)
        total = total_result.scalar() or 0

        # 2. 分頁
        if size > 0:
            stmt = stmt.offset((page - 1) * size).limit(size)

        result = await self.db.execute(stmt)
        items = result.scalars().all()

        pages = ceil(total / size) if size > 0 else 0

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
