from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Select, SQLColumnExpression, asc, desc, exists, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.features.fitness.models import Exercise, WorkoutSession, WorkoutSet
from app.features.fitness.repositories._loaders import exercise_read_opts, exercise_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.catalog_search import apply_order, apply_scope, keyword_filter
from app.shared.constants import SearchScope
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import now_utc


class ExerciseRepository(BaseRepository[Exercise]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Exercise, db=db)

    async def get_by_id(self, record_id: int) -> Exercise | None:
        """覆寫：寫入與 Fork 路徑僅載入 scalar 欄位。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*exercise_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_update(self, record_id: int) -> Exercise | None:
        """鎖定active Exercise並強制重讀最新scalar state。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
            .options(*exercise_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id_for_update(self, record_id: int) -> Exercise | None:
        """PATCH 用：鎖定 Exercise 並預載關聯，避免和並行 hard DELETE 競態寫入 stale row。
        `of=self.model` 把 FOR UPDATE 限定在 exercises 本身，避免 Postgres 對 outer join 的 nullable 一側上鎖報錯。
        """
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .with_for_update(of=self.model)
            .execution_options(populate_existing=True)
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id(self, record_id: int) -> Exercise | None:
        """ExerciseRead 查詢預載代表圖片。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id_fresh(self, record_id: int) -> Exercise | None:
        """PATCH後建立回應DTO前使用：強制覆蓋identity map，避免`update()`內部
        scalar-only refetch留下的noload image_file殘留（M-SP2-B05-02）。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*self._read_opts())
            .execution_options(populate_existing=True)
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
        mine_first: bool = True,
    ) -> PaginationResult[Exercise]:

        stmt = select(self.model).where(self.model.deleted_at.is_(None))

        stmt = apply_scope(stmt, self.model, user_id, scope, used_ids=self._trained_exercise_ids(user_id))
        if keyword:
            stmt = stmt.where(keyword_filter([self.model.name, self.model.part, self.model.exercise_type], keyword))
        stmt = apply_order(
            stmt,
            self.model,
            user_id,
            scope=scope,
            keyword=keyword,
            sort_by=sort_by,
            order=order,
            mine_first=mine_first,
        )
        stmt = stmt.options(*self._read_opts())
        return await self._paginate(stmt, page, per_page)

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[Exercise]:
        """
        [PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動的公開動作庫與自己的私人項目。
        Exercise 是全站共用的 wiki 目錄，不能只查自己的——裝置需要公開目錄本身，也需要自己的 Fork/私人項目。
        """
        return await self._list_changed_since(
            or_(self.model.is_public.is_(True), self.model.creator_id == user_id),
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._read_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 公開動作庫與這個使用者自己私人項目的最新 updated_at。"""
        return await self._latest_changed_at(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))

    async def search_exercises_for_admin(  # noqa: PLR0913
        self,
        keyword: str | None = None,
        is_public: bool | None = None,
        creator_id: int | None = None,
        page: int = 1,
        per_page: int = 20,
        sort_by: Literal["updated_at", "created_at", "name", "part", "exercise_type"] = "updated_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> PaginationResult[Exercise]:
        conditions: list[ColumnElement[bool]] = [self.model.deleted_at.is_(None)]
        if is_public is not None:
            conditions.append(self.model.is_public.is_(is_public))
        if creator_id is not None:
            conditions.append(self.model.creator_id == creator_id)
        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            conditions.append(
                or_(
                    self.model.name.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.part.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.exercise_type.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )

        sort_column = getattr(self.model, sort_by, self.model.updated_at)
        sort_func = desc if order == "desc" else asc
        stmt = select(self.model).where(*conditions).order_by(sort_func(sort_column))
        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))
        stmt = stmt.order_by(desc(self.model.id)).options(*self._read_opts())
        return await self._paginate(stmt, page, per_page)

    async def is_exercise_exists(
        self,
        name: str,
        part: str | None,
        exclude_id: int | None = None,
    ) -> bool:
        """檢查全站active Public root；語意對齊global expression unique index。"""
        normalized_part = part or ""
        conditions = [
            func.lower(self.model.name) == name.lower(),
            func.lower(func.coalesce(self.model.part, "")) == normalized_part.lower(),
            self.model.parent_id.is_(None),
            self.model.is_public.is_(True),
            self.model.deleted_at.is_(None),
        ]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)

        stmt = select(self.model.id).where(*conditions)
        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_public_by_name_and_part(self, name: str, part: str | None) -> Exercise | None:
        """依正規化名稱＋部位尋找現存的 active Public root，供建立動作時判斷要不要改成 fork。"""
        stmt = (
            select(self.model)
            .where(
                func.lower(self.model.name) == name.lower(),
                func.lower(func.coalesce(self.model.part, "")) == (part or "").lower(),
                self.model.parent_id.is_(None),
                self.model.is_public.is_(True),
                self.model.deleted_at.is_(None),
            )
            .options(*exercise_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> Exercise | None:
        """依 creator 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.client_uuid == client_uuid,
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_forked_item(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_exercise_id,
                self.model.deleted_at.is_(None),
            )
            .options(*exercise_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_forked_item_for_update(self, user_id: int, original_exercise_id: int) -> Exercise | None:
        """鎖定User對Public Exercise的active Fork，供Workout寫入排序。"""
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_exercise_id,
                self.model.deleted_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
            .options(*exercise_scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_public_active_ids(self, exercise_ids: list[int]) -> set[int]:
        """回傳 ids 中「存活的 Public Exercise」子集（課表只能引用 Public Exercise）；一次批次查詢。"""
        if not exercise_ids:
            return set()
        stmt = select(self.model.id).where(
            self.model.id.in_(exercise_ids),
            self.model.is_public.is_(True),
            self.model.deleted_at.is_(None),
        )
        return set((await self.db.execute(stmt)).scalars().all())

    async def list_for_display(self, exercise_ids: list[int]) -> list[Exercise]:
        """批次載入動作顯示資料（含代表圖片）；刻意包含已軟刪除的列，讓呼叫端標示「已不可用」。"""
        if not exercise_ids:
            return []
        stmt = select(self.model).where(self.model.id.in_(exercise_ids)).options(*self._read_opts())
        return list((await self.db.execute(stmt)).scalars().all())

    async def has_dependencies(self, exercise_id: int) -> bool:
        """檢查直接WorkoutSet或Private Fork lineage引用。"""
        stmt = select(
            or_(
                exists().where(WorkoutSet.exercise_id == exercise_id),
                exists().where(self.model.parent_id == exercise_id),
            )
        )
        result = await self.db.execute(stmt)
        return bool(result.scalar())

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被動作主圖引用的 image_file_id 子集（批次 reference projection）。"""
        if not file_ids:
            return set()
        stmt = select(self.model.image_file_id).where(
            self.model.image_file_id.in_(file_ids),
            self.model.image_file_id.is_not(None),
        )
        result = await self.db.execute(stmt)
        return {row for row in result.scalars().all() if row is not None}

    async def assign_image_to_empty_forks(self, public_exercise_id: int, image_file_id: int) -> int:
        """將 Public Exercise 代表圖片批次指派給圖片為空的直接 Fork。"""
        stmt = (
            update(self.model)
            .where(
                self.model.parent_id == public_exercise_id,
                self.model.is_public.is_(False),
                self.model.image_file_id.is_(None),
                self.model.deleted_at.is_(None),
            )
            .values(image_file_id=image_file_id, updated_at=now_utc())
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount

    async def count_fork_image_gaps(self) -> int:
        """統計全部 Public 根項目底下代表圖片為空、可被補上的 Private Fork 數。"""
        public, fork = aliased(Exercise), aliased(Exercise)
        stmt = (
            select(func.count())
            .select_from(fork)
            .join(public, fork.parent_id == public.id)
            .where(*self._public_fork_gap_conditions(public, fork))
        )
        return int((await self.db.execute(stmt)).scalar_one())

    async def assign_all_public_images_to_empty_forks(self) -> int:
        """以單一 UPDATE ... FROM 把全部 Public 根項目的代表圖片補給圖片為空的直接 Fork；回傳被更新的 Fork 數。"""
        public = aliased(Exercise)
        stmt = (
            update(self.model)
            .where(
                self.model.parent_id == public.id,
                *self._public_fork_gap_conditions(public, self.model),
            )
            .values(image_file_id=public.image_file_id, updated_at=now_utc())
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount

    async def touch_by_image_file(self, image_file_id: int) -> int:
        """共享 FileResource 被原地替換後，推進所有引用它的未刪除列（Public root 與 Fork）的 updated_at。

        `image_url` 由 FileResource 動態投影，不存在本表；不推進游標的話，PWA 增量同步不會重拉這些列，
        裝置會一直留著已失效的舊 URL（L-070）。
        """
        stmt = (
            update(self.model)
            .where(self.model.image_file_id == image_file_id, self.model.deleted_at.is_(None))
            .values(updated_at=now_utc())
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """動作主圖是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(Exercise.image_file_id == file_id_column)

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _public_fork_gap_conditions(public: Any, fork: Any) -> list[ColumnElement[bool]]:
        """Public 根項目（未刪除、已有圖片）與其圖片為空的私人 Fork（未刪除）。"""
        return [
            public.is_public.is_(True),
            public.parent_id.is_(None),
            public.deleted_at.is_(None),
            public.image_file_id.is_not(None),
            fork.is_public.is_(False),
            fork.deleted_at.is_(None),
            fork.image_file_id.is_(None),
        ]

    @staticmethod
    def _trained_exercise_ids(user_id: int) -> Select:
        """我的（未刪除）訓練紀錄直接引用過的動作 ID，供 unused_public 範圍排除。"""
        return (
            select(WorkoutSet.exercise_id)
            .join(WorkoutSession, WorkoutSession.id == WorkoutSet.session_id)
            .where(
                WorkoutSession.user_id == user_id,
                WorkoutSession.deleted_at.is_(None),
                WorkoutSet.deleted_at.is_(None),
            )
        )

    @staticmethod
    def _read_opts() -> LoaderOptions:
        """ExerciseRead 預載代表圖片，其餘 relationship 明確不載入。與 workout_session_repo.py
        共用同一份定義（見 _loaders.py.exercise_read_opts），避免兩處各自維護一份要手動同步。"""
        return exercise_read_opts()
