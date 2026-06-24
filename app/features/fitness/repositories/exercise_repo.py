from typing import Literal

from sqlalchemy import Select, and_, asc, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.features.fitness.models import Exercise, WorkoutSet
from app.shared.base_repository import BaseRepository
from app.shared.constants import SearchScope
from app.shared.types import PaginationResult


def _exercise_read_options() -> tuple:
    return (
        noload(Exercise.parent),
        noload(Exercise.creator),
        noload(Exercise.last_editor),
        noload(Exercise.children),
        noload(Exercise.images),
    )


class ExerciseRepository(BaseRepository[Exercise]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Exercise, db=db)

    async def get_by_id(self, record_id: int) -> Exercise | None:
        """覆寫：ExerciseRead 僅用 scalar 欄位，不預載 relationship。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*_exercise_read_options())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def search_exercises(  # noqa: PLR0913
        self,
        user_id: int,
        keyword: str | None = None,
        scope: SearchScope = SearchScope.ALL,
        page: int = 1,
        per_page: int = 20,
        sort_by: str = "updated_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> PaginationResult[Exercise]:

        stmt = select(self.model).where(self.model.deleted_at.is_(None))

        if scope == SearchScope.MINE:
            stmt = self._filter_mine_scope(stmt, user_id)
        elif scope == SearchScope.SMART:
            stmt = self._filter_smart_scope(stmt, user_id)
        else:
            stmt = self._filter_all_scope(stmt, user_id)

        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern),
                    self.model.part.ilike(pattern),
                    self.model.exercise_type.ilike(pattern),
                )
            )

        sort_column = getattr(self.model, sort_by, self.model.updated_at)
        sort_func = desc if order == "desc" else asc

        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),
            sort_func(sort_column),
        )

        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))
        stmt = stmt.options(*_exercise_read_options())
        return await self._paginate(stmt, page, per_page)

    async def is_exercise_exists(self, name: str, part: str | None, user_id: int) -> bool:
        stmt = select(self.model.id).where(
            self.model.name == name, self.model.creator_id == user_id, self.model.deleted_at.is_(None)
        )
        if part:
            stmt = stmt.where(self.model.part == part)

        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_forked_item(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_exercise_id,
                self.model.deleted_at.is_(None),
            )
            .options(*_exercise_read_options())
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

    async def get_forked_item_include_deleted(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        """
        [特殊查詢] 找尋是否已分支過（包含已軟刪除的紀錄）
        用途：避免重複分支，若發現已刪除的舊分支，應將其復活。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_exercise_id,
            )
            .options(*_exercise_read_options())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_include_deleted(self, record_id: int) -> Exercise | None:
        """
        [救援用] 取得動作資料 (無視軟刪除狀態)
        用途：當使用者嘗試使用一個「已刪除」的私人動作時，我們需要先撈出來才能復活它。
        """
        stmt = select(self.model).where(self.model.id == record_id).options(*_exercise_read_options())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    # ── 私有 ────────────────────────────────────────────────────────────────
    def _get_forked_parent_ids(self, user_id: int) -> Select:
        """取得「我已經 Fork 過」的來源動作 ID 列表"""
        return select(self.model.parent_id).where(
            self.model.creator_id == user_id, self.model.parent_id.is_not(None), self.model.deleted_at.is_(None)
        )

    def _filter_smart_scope(self, stmt: Select, user_id: int) -> Select:
        """Smart Scope: 我的私人 + (公開 - 我Fork過的)"""
        forked_subquery = self._get_forked_parent_ids(user_id)

        my_private = and_(self.model.creator_id == user_id, self.model.is_public.is_(False))
        valid_public = and_(self.model.is_public.is_(True), self.model.id.not_in(forked_subquery))
        return stmt.where(or_(my_private, valid_public))

    def _filter_mine_scope(self, stmt: Select, user_id: int) -> Select:
        """Mine Scope: 僅限我的，但若公開版被我Fork，隱藏公開版"""
        forked_subquery = self._get_forked_parent_ids(user_id)
        base_condition = self.model.creator_id == user_id
        smart_filter = or_(
            self.model.is_public.is_(False), and_(self.model.is_public.is_(True), self.model.id.not_in(forked_subquery))
        )
        return stmt.where(and_(base_condition, smart_filter))

    def _filter_all_scope(self, stmt: Select, user_id: int) -> Select:
        """All Scope: 全部公開 + 全部我的"""
        return stmt.where(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))
