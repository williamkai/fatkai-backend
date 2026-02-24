# app/repositories/exercise_repo.py
from typing import Any, Literal

from sqlalchemy import and_, asc, desc, or_, select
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

    # ==========================
    #  內部輔助邏輯
    # ==========================
    def _get_forked_parent_ids(self, user_id: int):
        """取得「我已經 Fork 過」的來源動作 ID 列表"""
        return select(self.model.parent_id).where(
            self.model.creator_id == user_id,
            self.model.parent_id.is_not(None),
            self.model.deleted_at.is_(None)
        )

    def _filter_smart_scope(self, stmt, user_id: int):
        """Smart Scope: 我的私人 + (公開 - 我Fork過的)"""
        forked_subquery = self._get_forked_parent_ids(user_id)

        my_private = and_(
            self.model.creator_id == user_id,
            self.model.is_public.is_(False)
        )
        valid_public = and_(
            self.model.is_public.is_(True),
            self.model.id.not_in(forked_subquery)
        )
        return stmt.where(or_(my_private, valid_public))

    def _filter_mine_scope(self, stmt, user_id: int):
        """Mine Scope: 僅限我的，但若公開版被我Fork，隱藏公開版"""
        forked_subquery = self._get_forked_parent_ids(user_id)

        # 基礎條件：一定是我的
        base_condition = self.model.creator_id == user_id

        # 過濾邏輯：(是私人) OR (是公開 且 沒有被我 Fork 過)
        smart_filter = or_(
            self.model.is_public.is_(False),
            and_(
                self.model.is_public.is_(True),
                self.model.id.not_in(forked_subquery)
            )
        )
        return stmt.where(and_(base_condition, smart_filter))

    def _filter_all_scope(self, stmt, user_id: int):
        """All Scope: 全部公開 + 全部我的"""
        return stmt.where(
            or_(
                self.model.is_public.is_(True),
                self.model.creator_id == user_id
            )
        )

    # ==========================
    #  主搜尋功能
    # ==========================
    async def search_exercises(  # noqa: PLR0913
            self,
            user_id: int,
            keyword: str | None = None,
            scope: str = "all",  # 預設改為 all
            page: int = 1,
            per_page: int = 20,  # size -> per_page
            sort_by: str = "updated_at",
            order: Literal["asc", "desc"] = "desc",
    ) -> dict[str, Any]:

        # 預設只搜尋未軟刪除的資料
        stmt = select(self.model).where(self.model.deleted_at.is_(None))

        # 1. Scope 過濾
        if scope == "mine":
            stmt = self._filter_mine_scope(stmt, user_id)
        elif scope == "smart":
            stmt = self._filter_smart_scope(stmt, user_id)
        else:  # default "all"
            stmt = self._filter_all_scope(stmt, user_id)

        # 2. 關鍵字過濾
        if keyword:
            pattern = f"%{keyword}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern),
                    self.model.part.ilike(pattern),
                    self.model.exercise_type.ilike(pattern)
                )
            )

        # 3. 排序邏輯
        # 特殊欄位映射：前端傳 "type" -> DB 欄位 "exercise_type"
        sort_field_name = "exercise_type" if sort_by == "type" else sort_by

        # 安全性：雖然 Schema 有擋，但 getattr 預防萬一
        sort_column = getattr(self.model, sort_field_name, self.model.updated_at)
        sort_func = desc if order == "desc" else asc

        stmt = stmt.order_by(
            desc(self.model.creator_id == user_id),  # 🔥 優先顯示自己建立的
            sort_func(sort_column)
        )

        # 穩定排序：若非 updated_at，則加它當第二鍵
        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))

        # 4. 分頁
        return await self.get_with_pagination_query(stmt, page, per_page)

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

    async def get_forked_item_include_deleted(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        """
        [特殊查詢] 找尋是否已分支過（包含已軟刪除的紀錄）
        用途：避免重複分支，若發現已刪除的舊分支，應將其復活。
        """
        stmt = select(self.model).where(
            self.model.creator_id == user_id,
            self.model.parent_id == original_exercise_id
            # ⚠️ 重點：這裡故意不加 deleted_at.is_(None) 的過濾條件
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_include_deleted(self, id: Any) -> Exercise | None:
        """
        [救援用] 取得動作資料 (無視軟刪除狀態)
        用途：當使用者嘗試使用一個「已刪除」的私人動作時，我們需要先撈出來才能復活它。
        """
        # ⚠️ 這裡只過濾 ID，不過濾 deleted_at
        stmt = select(self.model).where(self.model.id == id)
        result = await self.db.execute(stmt)
        return result.scalars().first()
