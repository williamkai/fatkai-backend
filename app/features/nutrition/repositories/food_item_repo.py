from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    SQLColumnExpression,
    and_,
    asc,
    delete,
    desc,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload, noload, selectinload

from app.database.postgres import execute_write
from app.features.nutrition.models import (
    DietLog,
    FoodItem,
    FoodVendor,
    FoodVendorItem,
    RecommendationBlocklistEntry,
)
from app.shared.base_repository import BaseRepository
from app.shared.catalog_search import apply_order, apply_scope, keyword_filter
from app.shared.constants import SearchScope
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import now_utc


@dataclass(frozen=True, slots=True)
class RecommendationCandidateFilter:
    """食物推薦候選的篩選條件；空集合代表不篩選（include_category_ids 以 None 代表不篩選，空集合代表什麼都不通過）。"""

    include_category_ids: frozenset[int] | None = None
    exclude_category_ids: frozenset[int] = field(default_factory=frozenset)
    vendor_ids: frozenset[int] = field(default_factory=frozenset)
    exclude_vendor_ids: frozenset[int] = field(default_factory=frozenset)
    channels: frozenset[str] = field(default_factory=frozenset)
    exclude_channels: frozenset[str] = field(default_factory=frozenset)
    exclude_allergens: frozenset[str] = field(default_factory=frozenset)
    blocked_by_user_id: int | None = None  # 排除此使用者推薦黑名單內的食物；None 代表不套用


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
        mine_first: bool = True,
        vendor_id: int | None = None,
        channel: str | None = None,
        category_id: int | None = None,
    ) -> PaginationResult[FoodItem]:

        stmt = select(self.model).where(self.model.deleted_at.is_(None))
        stmt = stmt.where(*self._vendor_conditions(vendor_id, channel))
        if category_id is not None:
            stmt = stmt.where(self.model.category_id == category_id)
        stmt = apply_scope(stmt, self.model, user_id, scope, used_ids=self._logged_food_ids(user_id))
        if keyword:
            stmt = stmt.where(self._keyword_condition(keyword))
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
            conditions.append(self._keyword_condition(keyword))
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

    async def list_public_roots_with_vendor(self, vendor_id: int) -> Sequence[FoodItem]:
        """在某廠商買得到的全部 active Public root（含其廠商關聯），供 Catalog Import 比對商品身分。"""
        linked = select(FoodVendorItem.food_item_id).where(FoodVendorItem.vendor_id == vendor_id)
        stmt = (
            select(self.model)
            .where(self.model.id.in_(linked), *self._active_public_root_conditions())
            .options(*self._scalar_with_listings_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def list_recommendation_candidates(
        self, criteria: RecommendationCandidateFilter | None = None
    ) -> Sequence[FoodItem]:
        """食物推薦候選：active Public root 且至少一個啟用中、未刪除的 Vendor 關聯，再套用篩選（唯讀，依 id 排序）。

        以 EXISTS 判斷 Vendor，避免一個食物因多個 Vendor 重複成多列；內部運算用，不分頁。
        """
        criteria = criteria or RecommendationCandidateFilter()
        conditions = [*self._recommendation_conditions(criteria), *self._allergen_conditions(criteria)]
        stmt = select(self.model).where(*conditions).options(*self._recommendation_opts()).order_by(self.model.id.asc())
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def count_allergen_unknown_excluded(self, criteria: RecommendationCandidateFilter) -> int:
        """通過其他篩選、卻只因過敏原為 NULL（未知）而被排除的食物數；未排除任何過敏原時為 0。"""
        if not criteria.exclude_allergens:
            return 0
        conditions = [*self._recommendation_conditions(criteria), self.model.allergens.is_(None)]
        result = await self.db.execute(select(func.count()).select_from(self.model).where(*conditions))
        return result.scalar_one()

    async def list_public_roots_by_lower_names(self, lower_names: set[str]) -> Sequence[FoodItem]:
        """名稱（不分大小寫）落在集合內的 active Public root，供 Catalog Import 一次檢查名稱衝突。"""
        stmt = (
            select(self.model)
            .where(func.lower(self.model.name).in_(lower_names), *self._active_public_root_conditions())
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def list_forks_of(self, parent_ids: set[int]) -> Sequence[FoodItem]:
        """指定 Public root 的 active Private Fork（全部使用者），供 Catalog Import 一併更新。"""
        stmt = (
            select(self.model)
            .where(
                self.model.parent_id.in_(parent_ids),
                self.model.is_public.is_(False),
                self.model.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def list_public_roots_by_ids(self, food_ids: set[int]) -> Sequence[FoodItem]:
        """依 ID 取 active Public root（含其廠商關聯），供 Catalog Import 連結既有食物。"""
        stmt = (
            select(self.model)
            .where(self.model.id.in_(food_ids), *self._active_public_root_conditions())
            .options(*self._scalar_with_listings_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def add_vendor_items(self, rows: list[dict[str, Any]]) -> None:
        """批次新增廠商關聯並一次 flush；同時推進這些食物的 updated_at，讓 PWA 增量同步看得到新的廠商。"""
        if rows:
            await self._save_to_db(instances=[FoodVendorItem(**row) for row in rows])
            await self._touch_foods({row["food_item_id"] for row in rows})

    async def copy_vendor_items(self, source_food_id: int, target_food_id: int) -> None:
        """建立 Fork 時複製來源食物的廠商關聯；Fork 是建立當下的個人副本，之後不隨來源變動。

        不複製 vendor_product_code：商品代碼是 Public root 的商品身分，在同一廠商內唯一
        （uq_food_vendor_item_code），複製給 Fork 會違反唯一索引；Fork 只需要知道在哪些廠商買得到。
        """
        source = select(
            literal(target_food_id, Integer),
            FoodVendorItem.vendor_id,
            FoodVendorItem.vendor_category_raw,
        ).where(FoodVendorItem.food_item_id == source_food_id)
        stmt = insert(FoodVendorItem).from_select(["food_item_id", "vendor_id", "vendor_category_raw"], source)
        await execute_write(self.db, stmt)
        await self._save_to_db()

    async def release_vendor_product_codes(self, food_id: int) -> None:
        """食物被軟刪除時釋放它的廠商商品代碼，保留廠商關聯本身。

        uq_food_vendor_item_code 不看 deleted_at；不釋放的話，同一代碼再次匯入會被已刪除食物佔住，整批 409。
        """
        stmt = (
            update(FoodVendorItem)
            .where(FoodVendorItem.food_item_id == food_id, FoodVendorItem.vendor_product_code.is_not(None))
            .values(vendor_product_code=None, updated_at=now_utc())
        )
        await execute_write(self.db, stmt)

    async def replace_vendor_ids(self, food_id: int, vendor_ids: list[int]) -> None:
        """以整組取代的語意更新食物的販售廠商；既有關聯保留其商品代碼，不依賴實例是否載入過關聯。"""
        removal = delete(FoodVendorItem).where(FoodVendorItem.food_item_id == food_id)
        if vendor_ids:
            removal = removal.where(FoodVendorItem.vendor_id.not_in(vendor_ids))
        await execute_write(self.db, removal)
        if vendor_ids:
            stmt = (
                pg_insert(FoodVendorItem)
                .values([{"food_item_id": food_id, "vendor_id": vendor_id} for vendor_id in vendor_ids])
                .on_conflict_do_nothing(index_elements=["food_item_id", "vendor_id"])
            )
            await execute_write(self.db, stmt)
        await self._save_to_db()
        await self._touch_foods({food_id})

    async def create_many(self, rows: list[dict[str, Any]]) -> list[FoodItem]:
        """批次建立並一次 flush，回傳已取得 id 的實例。"""
        instances = [self.model(**row) for row in rows]
        await self._save_to_db(instances=instances)
        return instances

    async def apply_changes(self, changes: list[tuple[FoodItem | FoodVendorItem, dict[str, Any]]]) -> None:
        """批次套用食物或廠商關聯的欄位變更並一次 flush；明確推進 updated_at 讓 PWA 增量同步看得到。"""
        touched: set[int] = set()
        for entity, values in changes:
            for field_name, value in values.items():
                setattr(entity, field_name, value)
            entity.updated_at = now_utc()
            if isinstance(entity, FoodVendorItem):
                touched.add(entity.food_item_id)
        await self._save_to_db()
        await self._touch_foods(touched)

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

    async def assign_image_to_empty_forks(
        self,
        public_food_id: int,
        image_file_id: int | None,
        external_image_url: str | None = None,
    ) -> int:
        """將 Public FoodItem 代表圖片（自有檔案與外部網址）批次補給對應欄位為空的直接 Fork。

        兩個欄位各自只補空值、互不影響；回傳至少有一個欄位被補上的 Fork 數。
        """
        gaps = self._fork_image_gap_conditions(self.model, image_file_id, external_image_url)
        if not gaps:
            return 0
        values: dict[str, Any] = {}
        if image_file_id is not None:
            values["image_file_id"] = func.coalesce(self.model.image_file_id, image_file_id)
        if external_image_url is not None:
            values["external_image_url"] = func.coalesce(self.model.external_image_url, external_image_url)
        stmt = (
            update(self.model)
            .where(
                self.model.parent_id == public_food_id,
                self.model.is_public.is_(False),
                self.model.deleted_at.is_(None),
                or_(*gaps),
            )
            .values(**values, updated_at=now_utc())
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount

    async def count_fork_image_gaps(self) -> tuple[int, int, int]:
        """統計全部 Public 根項目底下待補圖的 Fork：(檔案圖缺口數, 外部圖缺口數, 至少一項缺口的 Fork 數)。"""
        public, fork = aliased(FoodItem), aliased(FoodItem)
        file_gap = and_(fork.image_file_id.is_(None), public.image_file_id.is_not(None))
        external_gap = and_(fork.external_image_url.is_(None), public.external_image_url.is_not(None))
        stmt = (
            select(
                func.count().filter(file_gap),
                func.count().filter(external_gap),
                func.count().filter(or_(file_gap, external_gap)),
            )
            .select_from(fork)
            .join(public, fork.parent_id == public.id)
            .where(*self._public_fork_conditions(public, fork))
        )
        row = (await self.db.execute(stmt)).one()
        return int(row[0]), int(row[1]), int(row[2])

    async def assign_all_public_images_to_empty_forks(self) -> int:
        """以單一 UPDATE ... FROM 把全部 Public 根項目的代表圖片補給欄位為空的直接 Fork；回傳被更新的 Fork 數。"""
        public = aliased(FoodItem)
        file_gap = and_(self.model.image_file_id.is_(None), public.image_file_id.is_not(None))
        external_gap = and_(self.model.external_image_url.is_(None), public.external_image_url.is_not(None))
        stmt = (
            update(self.model)
            .where(
                self.model.parent_id == public.id,
                *self._public_fork_conditions(public, self.model),
                or_(file_gap, external_gap),
            )
            .values(
                image_file_id=func.coalesce(self.model.image_file_id, public.image_file_id),
                external_image_url=func.coalesce(self.model.external_image_url, public.external_image_url),
                updated_at=now_utc(),
            )
            .execution_options(synchronize_session=False)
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

    async def delete_blocklist_entries(self, food_id: int) -> int:
        """刪除所有使用者對該食物的推薦黑名單項目。

        FoodItem 改為軟刪除後資料庫不會觸發 ON DELETE CASCADE；這裡明確清除，
        與 ADR-0014「食物下架時一併清除」一致，也讓黑名單 total 不含已下架食物。
        """
        stmt = delete(RecommendationBlocklistEntry).where(RecommendationBlocklistEntry.food_item_id == food_id)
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
    async def _touch_foods(self, food_ids: set[int]) -> None:
        """推進食物的 updated_at：廠商關聯變動不會更新食物本身，裝置的增量同步需要靠它得知有變動。"""
        if food_ids:
            stmt = update(self.model).where(self.model.id.in_(food_ids)).values(updated_at=now_utc())
            await execute_write(self.db, stmt)

    @staticmethod
    def _public_fork_conditions(public: Any, fork: Any) -> list[ColumnElement[bool]]:
        """Public 根項目（未刪除）與其私人 Fork（未刪除）的共同篩選條件。"""
        return [
            public.is_public.is_(True),
            public.parent_id.is_(None),
            public.deleted_at.is_(None),
            fork.is_public.is_(False),
            fork.deleted_at.is_(None),
        ]

    @staticmethod
    def _fork_image_gap_conditions(
        model: Any,
        image_file_id: int | None,
        external_image_url: str | None,
    ) -> list[ColumnElement[bool]]:
        gaps: list[ColumnElement[bool]] = []
        if image_file_id is not None:
            gaps.append(model.image_file_id.is_(None))
        if external_image_url is not None:
            gaps.append(model.external_image_url.is_(None))
        return gaps

    @staticmethod
    def _active_public_root_conditions() -> list[ColumnElement[bool]]:
        return [FoodItem.parent_id.is_(None), FoodItem.is_public.is_(True), FoodItem.deleted_at.is_(None)]

    @staticmethod
    def _keyword_condition(keyword: str) -> ColumnElement[bool]:
        """名稱、品牌或任一販售廠商名稱符合關鍵字。"""
        pattern = f"%{escape_like(keyword)}%"
        by_vendor_name = (
            select(FoodVendorItem.food_item_id)
            .join(FoodVendor, FoodVendor.id == FoodVendorItem.vendor_id)
            .where(FoodVendor.name.ilike(pattern, escape=LIKE_ESCAPE_CHAR), FoodVendor.deleted_at.is_(None))
        )
        return or_(keyword_filter([FoodItem.name, FoodItem.brand], keyword), FoodItem.id.in_(by_vendor_name))

    @staticmethod
    def _vendor_conditions(vendor_id: int | None, channel: str | None) -> list[ColumnElement[bool]]:
        """依販售廠商或通路類型篩選：任一關聯符合即可。"""
        if vendor_id is None and channel is None:
            return []
        linked = select(FoodVendorItem.food_item_id).join(FoodVendor, FoodVendor.id == FoodVendorItem.vendor_id)
        linked = linked.where(FoodVendor.deleted_at.is_(None))
        if vendor_id is not None:
            linked = linked.where(FoodVendorItem.vendor_id == vendor_id)
        if channel is not None:
            linked = linked.where(FoodVendor.channel == channel)
        return [FoodItem.id.in_(linked)]

    @staticmethod
    def _logged_food_ids(user_id: int) -> Select:
        """我的（未刪除）飲食紀錄直接引用過的食物 ID，供 unused_public 範圍排除。"""
        return select(DietLog.food_item_id).where(
            DietLog.user_id == user_id,
            DietLog.food_item_id.is_not(None),
            DietLog.deleted_at.is_(None),
        )

    @staticmethod
    def _scalar_opts() -> LoaderOptions:
        """FoodItem 完全不載入 relationship。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            noload(FoodItem.image_file),
            noload(FoodItem.vendor_items),
            noload(FoodItem.category),
        )

    @staticmethod
    def _scalar_with_listings_opts() -> LoaderOptions:
        """Catalog Import 用：只多載入廠商關聯（to-many），不載入廠商本身與其他 relationship。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            noload(FoodItem.image_file),
            noload(FoodItem.category),
            selectinload(FoodItem.vendor_items),
        )

    @staticmethod
    def _read_opts() -> LoaderOptions:
        """FoodRead 預載代表圖片與分類（to-one）、販售廠商（to-many），其餘 relationship 明確不載入。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            joinedload(FoodItem.image_file),
            selectinload(FoodItem.vendor_items).joinedload(FoodVendorItem.vendor),
            joinedload(FoodItem.category),
        )

    @staticmethod
    def _recommendation_conditions(criteria: RecommendationCandidateFilter) -> list[ColumnElement[bool]]:
        """推薦候選的來源、分類與 Vendor 條件（不含過敏原）。

        Vendor 的啟用條件與 vendor_id／channel 篩選放在同一個 EXISTS，確保是同一條關聯同時滿足。
        """
        sold_by = [FoodVendor.is_active.is_(True), FoodVendor.deleted_at.is_(None)]
        if criteria.vendor_ids:
            sold_by.append(FoodVendor.id.in_(criteria.vendor_ids))
        if criteria.channels:
            sold_by.append(FoodVendor.channel.in_(criteria.channels))
        conditions: list[ColumnElement[bool]] = [
            *FoodItemRepository._active_public_root_conditions(),
            FoodItemRepository._vendor_link_exists(sold_by),
        ]
        excluded = [
            *([FoodVendor.id.in_(criteria.exclude_vendor_ids)] if criteria.exclude_vendor_ids else []),
            *([FoodVendor.channel.in_(criteria.exclude_channels)] if criteria.exclude_channels else []),
        ]
        if excluded:
            conditions.append(
                ~FoodItemRepository._vendor_link_exists(
                    [FoodVendor.is_active.is_(True), FoodVendor.deleted_at.is_(None), or_(*excluded)]
                )
            )
        if criteria.blocked_by_user_id is not None:
            conditions.append(
                ~exists().where(
                    RecommendationBlocklistEntry.user_id == criteria.blocked_by_user_id,
                    RecommendationBlocklistEntry.food_item_id == FoodItem.id,
                )
            )
        if criteria.include_category_ids is not None:
            conditions.append(FoodItem.category_id.in_(criteria.include_category_ids))
        if criteria.exclude_category_ids:
            # NULL 分類不屬於任何被排除的分類，必須保留
            conditions.append(
                or_(FoodItem.category_id.is_(None), FoodItem.category_id.not_in(criteria.exclude_category_ids))
            )
        return conditions

    @staticmethod
    def _allergen_conditions(criteria: RecommendationCandidateFilter) -> list[ColumnElement[bool]]:
        """排除過敏原：宣告含者排除，NULL（未知）一律排除，宣告不含（空陣列）者保留。"""
        if not criteria.exclude_allergens:
            return []
        return [
            FoodItem.allergens.is_not(None),
            ~FoodItem.allergens.op("&&", is_comparison=True)(sorted(criteria.exclude_allergens)),
        ]

    @staticmethod
    def _vendor_link_exists(vendor_conditions: Sequence[ColumnElement[bool]]) -> ColumnElement[bool]:
        """該食物存在一條 Vendor 關聯，其 Vendor 同時滿足所有條件。"""
        return (
            select(FoodVendorItem.id)
            .join(FoodVendor, FoodVendor.id == FoodVendorItem.vendor_id)
            .where(FoodVendorItem.food_item_id == FoodItem.id, *vendor_conditions)
            .exists()
        )

    @staticmethod
    def _recommendation_opts() -> LoaderOptions:
        """食物推薦卡片：分類與代表圖片（to-one）、Vendor 關聯與其 Vendor（to-many），其餘不載入。"""
        return (
            noload(FoodItem.creator),
            noload(FoodItem.last_editor),
            noload(FoodItem.parent),
            noload(FoodItem.derived_items),
            joinedload(FoodItem.image_file),
            joinedload(FoodItem.category),
            selectinload(FoodItem.vendor_items).joinedload(FoodVendorItem.vendor),
        )
