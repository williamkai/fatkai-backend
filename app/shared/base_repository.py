from collections.abc import Sequence
from datetime import datetime
from math import ceil
from typing import Any, cast
from uuid import UUID

from sqlalchemy import Select, asc, delete, func, literal, select, tuple_, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions as exc
from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.database.postgres import save_to_db
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.date_utils import now_utc


class BaseRepository[ModelType: Base]:
    def __init__(self, model: type[ModelType], db: AsyncSession) -> None:
        self.model = model
        self.db = db

    async def refresh(self, instance: ModelType) -> None:
        """重新從資料庫載入物件狀態，避免 Service 層直接存取 self.db。"""
        await self.db.refresh(instance)

    async def get_by_id(self, record_id: Any) -> ModelType | None:
        stmt = select(self.model).where(self.model.id == record_id)
        stmt = self._filter_not_deleted(stmt)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_by_uuid(self, record_uuid: str | UUID) -> ModelType | None:
        """通用 UUID 查詢；目前生產路徑無呼叫者（`User` 走覆寫版本）。
        為未來 uuid 主鍵 model 預留，見 known-design-decisions.md §38。
        """
        target = next((getattr(self.model, col) for col in ("uuid", "user_uuid") if hasattr(self.model, col)), None)
        if target is None:
            raise exc.DatabaseError(message=f"模型 {self.model.__name__} 尚未定義 UUID 識別欄位")

        stmt = select(self.model).where(target == record_uuid)
        stmt = self._filter_not_deleted(stmt)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[ModelType]:
        stmt = select(self.model)
        stmt = self._filter_not_deleted(stmt)
        stmt = stmt.offset(skip).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def create(self, obj_in: dict[str, Any]) -> ModelType:
        db_obj = self.model(**obj_in)
        await self._save_to_db(instances=db_obj)
        await self.db.refresh(db_obj)
        return db_obj

    async def update(self, record_id: Any, obj_in: dict[str, Any]) -> ModelType | None:
        if not obj_in:
            return await self.get_by_id(record_id)
        stmt = (
            update(self.model)
            .where(self.model.id == record_id)
            .values(**obj_in)
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self._save_to_db()
        return await self.get_by_id(record_id)

    async def update_instance(self, db_obj: ModelType, obj_in: dict[str, Any]) -> ModelType:
        """針對已載入的 ORM 實例進行更新，避免重複 SELECT"""
        if not obj_in:
            return db_obj

        for field, value in obj_in.items():
            setattr(db_obj, field, value)

        await self._save_to_db()
        await self.db.refresh(db_obj)
        return db_obj

    async def delete(self, record_id: Any) -> bool:
        stmt = delete(self.model).where(self.model.id == record_id)
        result: CursorResult = await self.db.execute(stmt)  # type: ignore[assignment]
        await self._save_to_db()
        self.db.expire_all()
        return result.rowcount > 0

    async def soft_delete(self, record_id: Any) -> bool:
        """軟刪除：將 deleted_at 設為當前時間，僅適用於有 SoftDeleteMixin 的 Model。
        與 delete() 分開定義，讓 Service 明確選擇刪除語意（Exercise 智慧刪除仍用 delete()）。

        同時明確更新 updated_at（而非依賴 Column onupdate）：這是 Core `update()`
        bulk 語句，SQLAlchemy 的 onupdate default 不保證套用；PWA 本地鏡像的增量同步
        （見 body-metric /sync）靠 updated_at 判斷「有異動」，沒有一起更新的話，
        裝置離線時被刪除的紀錄會永遠追不到，本地會留下刪不掉的殭屍資料。
        """
        if not hasattr(self.model, "deleted_at"):
            raise exc.DatabaseError(message=f"模型 {self.model.__name__} 不支援軟刪除")
        values: dict[str, Any] = {"deleted_at": now_utc()}
        if hasattr(self.model, "updated_at"):
            values["updated_at"] = now_utc()
        stmt = (
            update(self.model)
            .where(self.model.id == record_id)
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        result: CursorResult = await self.db.execute(stmt)  # type: ignore[assignment]
        await self._save_to_db()
        self.db.expire_all()
        return result.rowcount > 0

    async def get_with_pagination_query(
        self,
        stmt: Select,
        page: int = 1,
        per_page: int = 20,
        as_mapping: bool = False,
        *,
        order_by_id: bool = True,
    ) -> dict[str, Any]:
        page = max(1, page)
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total_result = await self.db.execute(count_stmt)
        total = total_result.scalar() or 0

        # 補上主鍵作為次要排序鍵，確保 total order 穩定；呼叫端既有排序鍵不受影響。
        # GROUP BY 查詢不能排序未分組的主鍵，呼叫端需自行以唯一分組鍵排序並傳 order_by_id=False。
        if order_by_id:
            stmt = stmt.order_by(self.model.id)

        if per_page > 0:
            stmt = stmt.offset((page - 1) * per_page).limit(per_page)

        result = await self.db.execute(stmt)
        items = result.mappings().all() if as_mapping else result.scalars().unique().all()
        total_pages = ceil(total / per_page) if per_page > 0 else 0

        return {"items": items, "total": total, "page": page, "per_page": per_page, "total_pages": total_pages}

    async def _list_changed_since(
        self,
        *conditions: Any,
        since: datetime | None,
        page: int,
        per_page: int,
        options: LoaderOptions = (),
        after_id: int | None = None,
    ) -> PaginationResult[ModelType]:
        """PWA 本地鏡像同步共用查詢：依 updated_at 游標分頁查詢異動紀錄。
        故意不呼叫 _filter_not_deleted：軟刪除的紀錄也要回傳，讓裝置知道要從本地鏡像移除。
        since 為 None 代表裝置尚無本地鏡像，回傳全部歷史（含已刪除）當作初始化。
        帶 after_id 時改用 (updated_at, id) keyset 條件並忽略 page：offset 分頁在翻頁途中有列被更新時
        會讓後面的列前移而被永久跳過（R-034）；未帶則維持 offset 分頁以相容舊客戶端。
        """
        model = cast(type[TimestampMixin], self.model)
        stmt = select(self.model).where(*conditions).options(*options)
        if since is not None and after_id is not None:
            stmt = stmt.where(tuple_(model.updated_at, self.model.id) > tuple_(literal(since), literal(after_id)))
            page = 1
        elif since is not None:
            stmt = stmt.where(model.updated_at > since)
        stmt = stmt.order_by(asc(model.updated_at), asc(self.model.id))
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def _latest_changed_at(self, *conditions: Any) -> datetime | None:
        """PWA 同步檢查點共用查詢：回傳條件範圍內最新的 updated_at（含軟刪除，語意同 _list_changed_since）。"""
        model = cast(type[TimestampMixin], self.model)
        stmt = select(func.max(model.updated_at)).where(*conditions)
        return (await self.db.execute(stmt)).scalar()

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _save_to_db(self, instances: Any = None) -> None:
        """統一 flush 入口，commit 決策交由 get_db() 管理。"""
        await save_to_db(self.db, instances=instances)

    def _filter_not_deleted(self, stmt: Select) -> Select:
        """過濾已軟刪除的資料"""
        if hasattr(self.model, "deleted_at"):
            model = cast(type[SoftDeleteMixin], self.model)
            return stmt.where(model.deleted_at.is_(None))
        return stmt

    async def _paginate(self, stmt: Select, page: int = 1, per_page: int = 20) -> PaginationResult[ModelType]:
        """將 get_with_pagination_query 結果包裝為 PaginationResult，消除各 Repo 的重複樣板。"""
        raw = await self.get_with_pagination_query(stmt, page, per_page)
        return PaginationResult[ModelType](
            items=raw["items"],
            total=raw["total"],
            page=raw["page"],
            per_page=raw["per_page"],
            total_pages=raw["total_pages"],
        )


__all__ = ["BaseRepository", "save_to_db"]
