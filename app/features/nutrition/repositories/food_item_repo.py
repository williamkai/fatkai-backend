from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Select, SQLColumnExpression, and_, asc, desc, exists, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.nutrition.models import DietLog, FoodItem
from app.shared.base_repository import BaseRepository
from app.shared.constants import SearchScope
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import now_utc


class FoodItemRepository(BaseRepository[FoodItem]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FoodItem, db=db)

    async def get_by_id(self, record_id: int) -> FoodItem | None:
        """覆寫：寫入與 Fork 路徑僅載入 scalar 欄位。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_update(self, record_id: int) -> FoodItem | None:
        """鎖定FoodItem並強制重讀最新scalar state。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id(self, record_id: int) -> FoodItem | None:
        """FoodRead 查詢預載代表圖片。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id_fresh(self, record_id: int) -> FoodItem | None:
        """Fork／建立後建立回應 DTO 前使用：強制覆蓋 identity map，避免 `create()`/`update_instance()`
        內部 `db.refresh()` 從未載入過 `image_file` 而殘留 unloaded 狀態（比照
        `ExerciseRepository.get_read_by_id_fresh`，見 M-NUT-01）。"""
        stmt = (
            select(self.model)
            .where(self.model.id == record_id, self.model.deleted_at.is_(None))
            .options(*self._read_opts())
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> FoodItem | None:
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

    async def get_forked_item_for_update(self, user_id: int, original_food_id: int) -> FoodItem | None:
        """
        建立 DietLog 專用：鎖定已 fork 的食物，避免 Snapshot 讀取到並行編輯中的不一致欄位。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_food_id,
                self.model.deleted_at.is_(None),
            )
            .with_for_update()  # 加上悲觀鎖
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_read_by_id_for_update(self, record_id: int) -> FoodItem | None:
        """PATCH 用：鎖定 FoodItem 並預載代表圖片，避免和並行 hard DELETE 競態寫入 stale row。

        `of=self.model` 把 FOR UPDATE 限定在 food_items 本身：image_file 是可為 null 的 outer join，
        Postgres 不允許對 outer join 的 nullable 一側整體上鎖。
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

    async def search_foods(  # noqa: PLR0913
        self,
        user_id: int,
        keyword: str | None = None,
        scope: SearchScope = SearchScope.ALL,
        page: int = 1,
        per_page: int = 20,
        sort_by: str = "updated_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> PaginationResult[FoodItem]:

        stmt = select(self.model).where(self.model.deleted_at.is_(None))

        if scope == SearchScope.MINE:
            stmt = self._filter_mine_scope(stmt, user_id)
        elif scope == SearchScope.SMART:
            stmt = self._filter_smart_scope(stmt, user_id)
        else:
            stmt = self._filter_all_scope(stmt, user_id)

        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                or_(
                    self.model.name.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.brand.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )

        sort_column = getattr(self.model, sort_by, self.model.updated_at)
        sort_func = desc if order == "desc" else asc
        stmt = stmt.order_by(
            # creator_id 為 NULL（系統內建／建立者已刪）時比較結果為 NULL，DESC 預設 NULLS FIRST，需明確排最後（S10）
            desc(self.model.creator_id == user_id).nulls_last(),
            sort_func(sort_column),
        )

        if sort_by != "updated_at":
            stmt = stmt.order_by(desc(self.model.updated_at))

        stmt = stmt.order_by(sort_func(self.model.id))
        stmt = stmt.options(*self._read_opts())
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[FoodItem]:
        """
        [PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動的公開食物庫與自己的私人項目。
        FoodItem 是全站共用的 wiki 目錄，不能只查自己的——裝置需要公開目錄本身，也需要自己的 Fork/私人項目。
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
        """[PWA 同步檢查點] 公開食物庫與這個使用者自己私人項目的最新 updated_at。"""
        return await self._latest_changed_at(or_(self.model.is_public.is_(True), self.model.creator_id == user_id))

    async def search_food_items_for_admin(  # noqa: PLR0913
        self,
        keyword: str | None = None,
        is_public: bool | None = None,
        creator_id: int | None = None,
        page: int = 1,
        per_page: int = 20,
        sort_by: Literal[
            "name", "updated_at", "created_at", "calories", "protein", "fat", "carbohydrates"
        ] = "updated_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> PaginationResult[FoodItem]:
        """Admin 查詢全部 FoodItem，不套用一般 User 的 owner scope。"""
        conditions: list[ColumnElement[bool]] = [self.model.deleted_at.is_(None)]
        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            conditions.append(
                or_(
                    self.model.name.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.brand.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )
        if is_public is not None:
            conditions.append(self.model.is_public.is_(is_public))
        if creator_id is not None:
            conditions.append(self.model.creator_id == creator_id)

        sort_column = getattr(self.model, sort_by)
        sort_func = desc if order == "desc" else asc
        stmt = (
            select(self.model)
            .where(*conditions)
            .order_by(sort_func(sort_column), sort_func(self.model.id))
            .options(*self._read_opts())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def is_food_exists(
        self,
        name: str,
        brand: str | None,
        *,
        exclude_id: int | None = None,
    ) -> bool:
        """檢查全站active Public root的名稱與品牌是否重複。"""
        conditions = [
            func.lower(self.model.name) == name.lower(),
            func.lower(func.coalesce(self.model.brand, "")) == (brand or "").lower(),
            self.model.parent_id.is_(None),
            self.model.is_public.is_(True),
            self.model.deleted_at.is_(None),
        ]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)

        stmt = select(self.model.id).where(*conditions)
        result = await self.db.execute(stmt)
        return result.scalars().first() is not None

    async def get_public_by_name_and_brand(self, name: str, brand: str | None) -> FoodItem | None:
        """依正規化名稱＋品牌尋找現存的 active Public root，供建立食物時判斷要不要改成 fork。"""
        stmt = (
            select(self.model)
            .where(
                func.lower(self.model.name) == name.lower(),
                func.lower(func.coalesce(self.model.brand, "")) == (brand or "").lower(),
                self.model.parent_id.is_(None),
                self.model.is_public.is_(True),
                self.model.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_forked_item(self, user_id: int, original_food_id: int) -> FoodItem | None:
        """
        查詢是否已經 Fork 過該食物

        注意：根據你的業務邏輯，如果使用者改了 Fork 後食物的名字，
        這個查詢依然會因為 original_food_id 找到它，避免重複 Fork。
        這是正確的 Snapshot 行為。

        只重用active Fork；tombstone Public source本身不會走到此查詢。
        """
        stmt = (
            select(self.model)
            .where(
                self.model.creator_id == user_id,
                self.model.parent_id == original_food_id,
                self.model.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def has_forks(self, public_food_id: int) -> bool:
        """Public FoodItem是否仍被任何Private Fork保留lineage。"""
        stmt = select(exists().where(self.model.parent_id == public_food_id))
        result = await self.db.execute(stmt)
        return bool(result.scalar())

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被食物主圖引用的 image_file_id 子集（批次 reference projection）。"""
        if not file_ids:
            return set()
        stmt = select(self.model.image_file_id).where(
            self.model.image_file_id.in_(file_ids),
            self.model.image_file_id.is_not(None),
        )
        result = await self.db.execute(stmt)
        return {row for row in result.scalars().all() if row is not None}

    async def assign_image_to_empty_forks(self, public_food_id: int, image_file_id: int) -> int:
        """將 Public FoodItem 代表圖片批次指派給圖片為空的直接 Fork。"""
        stmt = (
            update(self.model)
            .where(
                self.model.parent_id == public_food_id,
                self.model.is_public.is_(False),
                self.model.image_file_id.is_(None),
                self.model.deleted_at.is_(None),
            )
            .values(image_file_id=image_file_id, updated_at=now_utc())
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount

    async def clear_diet_log_references(self, food_id: int) -> int:
        """把引用該食物的 DietLog.food_item_id 設為 NULL，並推進 updated_at。

        FoodItem 改為軟刪除後資料庫不會觸發 ON DELETE SET NULL；這裡明確寫入並推進同步游標，
        已同步的裝置才收得到「food_item_id 已清空」的變更（L-071），歷史營養快照不受影響。
        """
        stmt = (
            update(DietLog)
            .where(DietLog.food_item_id == food_id)
            .values(food_item_id=None, updated_at=now_utc())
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
        """食物主圖是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(FoodItem.image_file_id == file_id_column)

    # ── 私有 ────────────────────────────────────────────────────────────────
    def _get_forked_parent_ids(self, user_id: int) -> Select:
        """
        取得「我已經 Fork 過」的來源食物 ID 列表 (Subquery)
        對應舊版: _get_forked_public_ids
        """
        return select(self.model.parent_id).where(
            self.model.creator_id == user_id,
            self.model.parent_id.is_not(None),
            self.model.deleted_at.is_(None),
        )

    def _filter_smart_scope(self, stmt: Select, user_id: int) -> Select:
        """
        Smart Scope (智慧顯示):
        1. 我的私人食物 (is_public=False)
        2. 公開食物 (is_public=True)，但排除掉「我已經 Fork 過」的來源
        """
        forked_subquery = self._get_forked_parent_ids(user_id)
        my_private = and_(self.model.creator_id == user_id, self.model.is_public.is_(False))
        valid_public = and_(self.model.is_public.is_(True), self.model.id.not_in(forked_subquery))

        return stmt.where(or_(my_private, valid_public))

    def _filter_mine_scope(self, stmt: Select, user_id: int) -> Select:
        """
        Mine Scope: 我的私人 FoodItem + 我自己建立、但還沒被我 Fork 過的公開 FoodItem。
        同 Smart Scope，但公開那段只留「建立者是我自己」的（排除他人建立的公開項目）。
        """
        forked_subquery = self._get_forked_parent_ids(user_id)
        my_private = and_(self.model.creator_id == user_id, self.model.is_public.is_(False))
        my_public_not_forked = and_(
            self.model.creator_id == user_id,
            self.model.is_public.is_(True),
            self.model.id.not_in(forked_subquery),
        )
        return stmt.where(or_(my_private, my_public_not_forked))

    def _filter_all_scope(self, stmt: Select, user_id: int) -> Select:
        """All Scope: 所有 Public FoodItem + 我自己的私人 FoodItem（不做 Fork 排除，單純聯集）。"""
        my_private = and_(self.model.creator_id == user_id, self.model.is_public.is_(False))
        return stmt.where(or_(self.model.is_public.is_(True), my_private))

    @staticmethod
    def _scalar_opts() -> LoaderOptions:
        """FoodItem 完全不載入 relationship。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            noload(FoodItem.image_file),
        )

    @staticmethod
    def _read_opts() -> LoaderOptions:
        """FoodRead 預載代表圖片，其餘 relationship 明確不載入。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            joinedload(FoodItem.image_file),
        )
