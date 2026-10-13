from collections.abc import Sequence

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import execute_write
from app.features.nutrition.models import FoodItem, FoodVendor, FoodVendorItem
from app.shared.base_repository import BaseRepository
from app.utils.date_utils import now_utc


class FoodVendorRepository(BaseRepository[FoodVendor]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FoodVendor, db=db)

    async def get_active_ids(self, vendor_ids: Sequence[int]) -> set[int]:
        """回傳給定 ID 中存在且啟用的廠商 ID，一次查詢驗證整組。
        加 FOR SHARE：與 `lock_for_delete` 的 FOR UPDATE 互斥，
        避免食物寫入與廠商刪除並行時留下指向已刪廠商的關聯（N10）。"""
        stmt = (
            select(self.model.id)
            .where(
                self.model.id.in_(vendor_ids),
                self.model.is_active.is_(True),
                self.model.deleted_at.is_(None),
            )
            .with_for_update(read=True, of=self.model)
        )
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def lock_for_delete(self, vendor_id: int) -> None:
        """鎖定廠商列（FOR UPDATE），等待並行中以此廠商建立／編輯食物的交易提交後，才檢查是否仍被引用。"""
        await self.db.execute(select(self.model.id).where(self.model.id == vendor_id).with_for_update())

    async def get_active_by_code(self, code: str) -> FoodVendor | None:
        """依穩定代碼取得啟用中的廠商，供匯入指定廠商。"""
        stmt = select(self.model).where(
            self.model.code == code,
            self.model.is_active.is_(True),
            self.model.deleted_at.is_(None),
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_all(self, *, include_inactive: bool) -> Sequence[FoodVendor]:
        """列出廠商（受限靜態集合，不分頁），依 sort_order、id 排序。"""
        conditions = [self.model.deleted_at.is_(None)]
        if not include_inactive:
            conditions.append(self.model.is_active.is_(True))
        stmt = select(self.model).where(*conditions).order_by(self.model.sort_order, self.model.id)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def is_name_taken(self, name: str, *, exclude_id: int | None = None) -> bool:
        """未刪除廠商名稱（不分大小寫）是否已存在。"""
        conditions = [func.lower(self.model.name) == name.lower(), self.model.deleted_at.is_(None)]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    async def is_code_taken(self, code: str, *, exclude_id: int | None = None) -> bool:
        """代碼是否已存在；含已刪除列，因為 code 在資料表為全域唯一。"""
        conditions = [self.model.code == code]
        if exclude_id is not None:
            conditions.append(self.model.id != exclude_id)
        result = await self.db.execute(select(exists().where(*conditions)))
        return bool(result.scalar())

    async def touch_linked_foods(self, vendor_id: int) -> None:
        """廠商改名後，推進所有關聯食物的 updated_at，讓 PWA 本地鏡像重新取得新的廠商名稱。"""
        linked = select(FoodVendorItem.food_item_id).where(FoodVendorItem.vendor_id == vendor_id)
        stmt = update(FoodItem).where(FoodItem.id.in_(linked)).values(updated_at=now_utc())
        await execute_write(self.db, stmt)

    async def is_referenced(self, vendor_id: int) -> bool:
        """是否仍有未刪除的 FoodItem 使用此廠商。"""
        stmt = select(
            exists().where(
                FoodVendorItem.vendor_id == vendor_id,
                FoodVendorItem.food_item_id == FoodItem.id,
                FoodItem.deleted_at.is_(None),
            )
        )
        result = await self.db.execute(stmt)
        return bool(result.scalar())
