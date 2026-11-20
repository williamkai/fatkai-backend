from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.shop.models import ProductCategory
from app.features.shop.repositories import ProductCategoryRepository
from app.features.shop.schemas.product_category_schema import (
    ProductCategoryCreate,
    ProductCategoryRead,
    ProductCategoryUpdate,
)

_DUPLICATE_MESSAGE = "分類名稱已存在"
_IN_USE_MESSAGE = "仍有商品使用此分類，無法刪除；請改為停用"


class ProductCategoryService:
    def __init__(self, session: AsyncSession, product_category_repo: ProductCategoryRepository) -> None:
        self.session = session
        self.product_category_repo = product_category_repo

    async def list_categories(self, *, include_inactive: bool) -> list[ProductCategoryRead]:
        """列出分類；前台只看啟用中，Admin 可含停用。"""
        categories = await self.product_category_repo.list_all(include_inactive=include_inactive)
        return [ProductCategoryRead.model_validate(category) for category in categories]

    async def create_category(self, obj_in: ProductCategoryCreate) -> ProductCategoryRead:
        if await self.product_category_repo.is_name_taken(obj_in.name):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            category = await self.product_category_repo.create(obj_in.model_dump())
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        await self.session.commit()
        return ProductCategoryRead.model_validate(category)

    async def update_category(self, category_id: int, obj_in: ProductCategoryUpdate) -> ProductCategoryRead:
        category = await self._get_or_raise(category_id)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(category, k) != v}
        if not changes:
            return ProductCategoryRead.model_validate(category)
        if "name" in changes and await self.product_category_repo.is_name_taken(
            changes["name"], exclude_id=category_id
        ):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            category = await self.product_category_repo.update_instance(category, changes)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        await self.session.commit()
        return ProductCategoryRead.model_validate(category)

    async def delete_category(self, category_id: int) -> bool:
        """刪除分類；仍有商品（含已刪除的商品）指向它時拒絕，請改為停用。"""
        await self._get_or_raise(category_id)
        if await self.product_category_repo.is_referenced(category_id):
            raise ConflictError(message=_IN_USE_MESSAGE)
        try:
            await self.product_category_repo.delete(category_id)
        except DatabaseError as db_err:
            # 檢查與刪除之間有商品被指派到此分類：外鍵 RESTRICT 擋下
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_IN_USE_MESSAGE) from db_err
            raise
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, category_id: int) -> ProductCategory:
        if not (category := await self.product_category_repo.get_by_id(category_id)):
            raise NotFoundError(message="找不到該分類")
        return category
