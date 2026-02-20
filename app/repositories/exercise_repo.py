# app/repositories/exercise_repo.py
from typing import Any

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Exercise, WorkoutSet
from app.repositories.base import BaseRepository


class ExerciseRepository(BaseRepository[Exercise]):
    def __init__(self, db: AsyncSession):
        super().__init__(model=Exercise, db=db)

    # 覆寫 get_by_id 支援軟刪除檢查
    async def get_by_id(self, id: Any) -> Exercise | None:
        stmt = select(self.model).where(
            self.model.id == id,
            self.model.deleted_at.is_(None)  # 確保未被軟刪除
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    def _filter_smart_scope(self, query, user_id: int):
        """Smart Scope 過濾邏輯 (自動過濾已 Fork 的公開動作)"""
        forked_subquery = select(self.model.parent_id).where(
            self.model.creator_id == user_id,
            self.model.parent_id.is_not(None),
            self.model.deleted_at.is_(None)
        )
        my_exercises = self.model.creator_id == user_id
        valid_public = and_(
            self.model.is_public.is_(True),
            self.model.id.not_in(forked_subquery)
        )
        return query.where(or_(my_exercises, valid_public))

    async def search_exercises(
            self,
            user_id: int,
            keyword: str | None = None,
            scope: str = "smart",
            page: int = 1,
            size: int = 20
    ) -> dict[str, Any]:
        # 預設只搜尋未軟刪除的資料
        stmt = select(self.model).where(self.model.deleted_at.is_(None))

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern),
                    self.model.part.ilike(pattern),
                    self.model.exercise_type.ilike(pattern)
                )
            )

        if scope == "mine":
            stmt = stmt.where(self.model.creator_id == user_id)
        elif scope == "all":
            stmt = stmt.where(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))
        else:  # default smart
            stmt = self._filter_smart_scope(stmt, user_id)

        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),
            desc(self.model.updated_at)
        )

        return await self.get_with_pagination_query(stmt, page, size)

    async def is_exercise_exists(self, name: str, part: str | None, user_id: int) -> bool:
        stmt = select(self.model.id).where(
            self.model.name == name,
            self.model.creator_id == user_id,
            self.model.deleted_at.is_(None)
        )
        if part:
            stmt = stmt.where(self.model.part == part)

        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_forked_item(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        stmt = select(self.model).where(
            self.model.creator_id == user_id,
            self.model.parent_id == original_exercise_id,
            self.model.deleted_at.is_(None)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def has_dependencies(self, exercise_id: int) -> bool:
        """
        檢查此動作是否被任何 WorkoutSet 關聯。
        利用 limit(1) 優化查詢效能，只要找到一筆就回傳 True。
        """
        stmt = select(WorkoutSet.id).where(WorkoutSet.exercise_id == exercise_id).limit(1)
        result = await self.db.execute(stmt)
        return result.scalars().first() is not None
