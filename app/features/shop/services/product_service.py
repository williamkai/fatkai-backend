from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.file.services import FileService
from app.features.shop.models import Product, ProductImage, ProductVariant
from app.features.shop.repositories import (
    ProductCategoryRepository,
    ProductImageRepository,
    ProductRepository,
    ProductVariantRepository,
)
from app.features.shop.repositories.product_variant_repo import ProductVariantDisplayRow
from app.features.shop.schemas.product_schema import (
    ProductAdminRead,
    ProductAdminSearchParams,
    ProductCreate,
    ProductImageRead,
    ProductPublicListRead,
    ProductPublicRead,
    ProductPublicSearchParams,
    ProductUpdate,
    ProductVariantCartRead,
    ProductVariantLookupParams,
    ProductVariantRead,
    ProductVariantWrite,
)
from app.features.shop.utils import is_variant_purchasable
from app.shared.base_schema import PageData

_NOT_FOUND_MESSAGE = "找不到該商品"
# 同一次請求內對調規格名稱時的暫時名稱；只存在於 flush 之間，不會被 commit
_RENAMING_PREFIX = "__renaming_"


class ProductService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        product_repo: ProductRepository,
        product_variant_repo: ProductVariantRepository,
        product_image_repo: ProductImageRepository,
        product_category_repo: ProductCategoryRepository,
        file_service: FileService,
    ) -> None:
        self.session = session
        self.product_repo = product_repo
        self.product_variant_repo = product_variant_repo
        self.product_image_repo = product_image_repo
        self.product_category_repo = product_category_repo
        self.file_service = file_service

    async def list_admin_products(self, params: ProductAdminSearchParams) -> PageData[ProductAdminRead]:
        result = await self.product_repo.paginate_admin(
            category_id=params.category_id, is_listed=params.is_listed, page=params.page, per_page=params.per_page
        )
        return PageData.from_pagination(result, [self._to_admin_read(product) for product in result.items])

    async def get_admin_product(self, product_id: int) -> ProductAdminRead:
        return await self._read_admin(product_id)

    async def create_product(self, admin_id: int, obj_in: ProductCreate) -> ProductAdminRead:
        """建立商品，連同規格與圖片為一個原子操作。"""
        await self._ensure_category_selectable(obj_in.category_id)
        await self.file_service.get_referenceable_images_for_update(admin_id, obj_in.image_file_ids)

        product = await self.product_repo.create(obj_in.model_dump(exclude={"variants", "image_file_ids"}))
        await self._sync_variants(product.id, [], obj_in.variants)
        await self._replace_images(product.id, obj_in.image_file_ids)
        result = await self._read_admin(product.id)
        await self.session.commit()
        return result

    async def update_product(self, admin_id: int, product_id: int, obj_in: ProductUpdate) -> ProductAdminRead:
        """更新商品；有送規格或圖片清單時整批同步，全部為一個原子操作。"""
        product = await self._get_or_raise(product_id)
        changes = obj_in.model_dump(exclude_unset=True, exclude={"variants", "image_file_ids"})
        if changes.get("category_id", product.category_id) != product.category_id:
            await self._ensure_category_selectable(changes["category_id"])
        existing_variants = await self.product_variant_repo.list_by_product(product_id)
        if obj_in.variants is not None:
            self._ensure_variant_ids_belong(existing_variants, obj_in.variants)
        if obj_in.image_file_ids is not None:
            await self._lock_newly_added_images(admin_id, product_id, obj_in.image_file_ids)

        await self.product_repo.update_instance(product, changes)
        if obj_in.variants is not None:
            await self._sync_variants(product_id, existing_variants, obj_in.variants)
        if obj_in.image_file_ids is not None:
            await self._replace_images(product_id, obj_in.image_file_ids)
        result = await self._read_admin(product_id)
        await self.session.commit()
        return result

    async def delete_product(self, product_id: int) -> bool:
        """軟刪除商品，並解除圖片關聯讓檔案可被回收；規格保留供既有訂單追溯。"""
        await self._get_or_raise(product_id)
        await self.product_image_repo.delete_by_product(product_id)
        await self.product_repo.soft_delete(product_id)
        await self.session.commit()
        return True

    async def list_public_products(self, params: ProductPublicSearchParams) -> PageData[ProductPublicListRead]:
        result = await self.product_repo.paginate_public(
            category_id=params.category_id, page=params.page, per_page=params.per_page
        )
        return PageData.from_pagination(result, [self._to_public_list_read(product) for product in result.items])

    async def get_public_product(self, product_id: int) -> ProductPublicRead:
        if not (product := await self.product_repo.get_public_detail(product_id)):
            raise NotFoundError(message=_NOT_FOUND_MESSAGE)
        return ProductPublicRead(
            id=product.id,
            category_id=product.category_id,
            category_name=product.category.name,
            name=product.name,
            description=product.description,
            variants=[ProductVariantRead.model_validate(variant) for variant in product.variants],
            images=self._to_image_reads(product),
        )

    async def lookup_public_variants(self, params: ProductVariantLookupParams) -> list[ProductVariantCartRead]:
        rows = await self.product_variant_repo.list_for_display(params.variant_ids)
        return [self._to_variant_cart_read(row) for row in rows]

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, product_id: int) -> Product:
        if not (product := await self.product_repo.get_by_id(product_id)):
            raise NotFoundError(message=_NOT_FOUND_MESSAGE)
        return product

    async def _read_admin(self, product_id: int) -> ProductAdminRead:
        if not (product := await self.product_repo.get_admin_detail(product_id)):
            raise NotFoundError(message=_NOT_FOUND_MESSAGE)
        return self._to_admin_read(product)

    async def _ensure_category_selectable(self, category_id: int) -> None:
        if not await self.product_category_repo.get_active_by_id(category_id):
            raise BusinessError(message="商品分類不存在或已停用")

    async def _lock_newly_added_images(self, admin_id: int, product_id: int, image_file_ids: list[int]) -> None:
        """只驗證這次新加入的圖片；商品原有的圖片可能由其他 Admin 上傳，保留時不重新檢查擁有者。"""
        current = set(await self.product_image_repo.list_file_ids_by_product(product_id))
        added = [file_id for file_id in image_file_ids if file_id not in current]
        await self.file_service.get_referenceable_images_for_update(admin_id, added)

    async def _sync_variants(
        self, product_id: int, existing: list[ProductVariant], payload: list[ProductVariantWrite]
    ) -> None:
        """以送來的清單為準：帶 id 更新、不帶 id 新增、未出現者軟刪除；清單位置即顯示順序。"""
        by_id = {variant.id: variant for variant in existing}
        removed = set(by_id) - {item.id for item in payload if item.id is not None}
        new_items: list[ProductVariant] = []
        try:
            # 先軟刪除再寫入，讓被刪除規格的名稱可在同一次請求被新規格沿用
            await self.product_variant_repo.soft_delete_by_ids(removed)
            await self._release_reused_names(by_id, removed, payload)
            for order, item in enumerate(payload):
                values = {"name": item.name, "price": item.price, "is_listed": item.is_listed, "sort_order": order}
                if item.id is None:
                    new_items.append(ProductVariant(product_id=product_id, **values))
                    continue
                for field, value in values.items():
                    setattr(by_id[item.id], field, value)
            await self.product_variant_repo.save_changes(new_items)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message="規格名稱重複") from db_err
            raise

    async def _release_reused_names(
        self, by_id: dict[int, ProductVariant], removed: set[int], payload: list[ProductVariantWrite]
    ) -> None:
        """保留的規格互換或接手彼此的名稱時，逐筆 UPDATE 會先撞到唯一索引；先把改名者換成暫時名稱並 flush。"""
        renamed = [
            by_id[item.id]
            for item in payload
            if item.id is not None and by_id[item.id].name.lower() != item.name.lower()
        ]
        kept_names = {variant.name.lower() for variant_id, variant in by_id.items() if variant_id not in removed}
        if not any(item.name.lower() in kept_names for item in payload if item.id is None or by_id[item.id] in renamed):
            return
        for variant in renamed:
            variant.name = f"{_RENAMING_PREFIX}{variant.id}"
        await self.product_variant_repo.save_changes()

    async def _replace_images(self, product_id: int, image_file_ids: list[int]) -> None:
        """整批取代圖片關聯；清單位置即顯示順序，第一張為封面。"""
        await self.product_image_repo.delete_by_product(product_id)
        new_items = [
            ProductImage(product_id=product_id, file_resource_id=file_id, sort_order=order)
            for order, file_id in enumerate(image_file_ids)
        ]
        await self.product_image_repo.save_changes(new_items)

    @staticmethod
    def _ensure_variant_ids_belong(existing: list[ProductVariant], payload: list[ProductVariantWrite]) -> None:
        existing_ids = {variant.id for variant in existing}
        if any(item.id is not None and item.id not in existing_ids for item in payload):
            raise NotFoundError(message="找不到該商品規格")

    @staticmethod
    def _to_image_reads(product: Product) -> list[ProductImageRead]:
        return [
            ProductImageRead(file_id=image.file_resource_id, url=image.file_resource.url, sort_order=image.sort_order)
            for image in product.images
        ]

    @staticmethod
    def _to_admin_read(product: Product) -> ProductAdminRead:
        return ProductAdminRead(
            id=product.id,
            category_id=product.category_id,
            category_name=product.category.name,
            name=product.name,
            description=product.description,
            is_listed=product.is_listed,
            variants=[ProductVariantRead.model_validate(variant) for variant in product.variants],
            images=ProductService._to_image_reads(product),
            created_at=product.created_at,
            updated_at=product.updated_at,
        )

    @staticmethod
    def _to_public_list_read(product: Product) -> ProductPublicListRead:
        # 前台查詢保證至少有一筆上架中的規格，且只載入上架中的規格
        prices = {variant.price for variant in product.variants}
        return ProductPublicListRead(
            id=product.id,
            category_id=product.category_id,
            category_name=product.category.name,
            name=product.name,
            description=product.description,
            variants=[ProductVariantRead.model_validate(variant) for variant in product.variants],
            cover_image_url=product.images[0].file_resource.url if product.images else None,
            min_price=min(prices),
            has_multiple_prices=len(prices) > 1,
        )

    @staticmethod
    def _to_variant_cart_read(row: ProductVariantDisplayRow) -> ProductVariantCartRead:
        variant = row.variant
        product = variant.product
        return ProductVariantCartRead(
            id=variant.id,
            name=variant.name,
            price=variant.price,
            product_id=product.id,
            product_name=product.name,
            cover_image_url=row.cover_image_url,
            is_purchasable=is_variant_purchasable(variant),
        )
