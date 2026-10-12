from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.models import FoodVendor
from app.features.nutrition.repositories import FoodVendorRepository
from app.features.nutrition.schemas.food_vendor_schema import FoodVendorCreate, FoodVendorRead, FoodVendorUpdate

_DUPLICATE_MESSAGE = "廠商代碼或名稱已存在"


class FoodVendorService:
    def __init__(self, session: AsyncSession, food_vendor_repo: FoodVendorRepository) -> None:
        self.session = session
        self.food_vendor_repo = food_vendor_repo

    async def list_vendors(self, *, include_inactive: bool) -> list[FoodVendorRead]:
        """列出廠商；一般使用者只看啟用中，Admin 可含停用。"""
        vendors = await self.food_vendor_repo.list_all(include_inactive=include_inactive)
        return [FoodVendorRead.model_validate(vendor) for vendor in vendors]

    async def create_vendor(self, obj_in: FoodVendorCreate) -> FoodVendorRead:
        if await self.food_vendor_repo.is_code_taken(obj_in.code) or await self.food_vendor_repo.is_name_taken(
            obj_in.name
        ):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            vendor = await self.food_vendor_repo.create(obj_in.model_dump())
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        await self.session.commit()
        return FoodVendorRead.model_validate(vendor)

    async def update_vendor(self, vendor_id: int, obj_in: FoodVendorUpdate) -> FoodVendorRead:
        vendor = await self._get_or_raise(vendor_id)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(vendor, k) != v}
        if not changes:
            return FoodVendorRead.model_validate(vendor)
        if "name" in changes and await self.food_vendor_repo.is_name_taken(changes["name"], exclude_id=vendor_id):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            vendor = await self.food_vendor_repo.update_instance(vendor, changes)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        if "name" in changes:
            await self.food_vendor_repo.touch_linked_foods(vendor_id)
        await self.session.commit()
        return FoodVendorRead.model_validate(vendor)

    async def delete_vendor(self, vendor_id: int) -> bool:
        """軟刪除廠商；仍有食物使用時拒絕，請改為停用。"""
        await self._get_or_raise(vendor_id)
        await self.food_vendor_repo.lock_for_delete(vendor_id)
        if await self.food_vendor_repo.is_referenced(vendor_id):
            raise ConflictError(message="仍有食物使用此廠商，無法刪除；請改為停用")
        await self.food_vendor_repo.soft_delete(vendor_id)
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, vendor_id: int) -> FoodVendor:
        if not (vendor := await self.food_vendor_repo.get_by_id(vendor_id)):
            raise NotFoundError(message="找不到該廠商")
        return vendor
