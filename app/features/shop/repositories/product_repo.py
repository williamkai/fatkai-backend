from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.features.shop.models import Product, ProductCategory, ProductImage, ProductVariant
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions, PaginationResult


class ProductRepository(BaseRepository[Product]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Product, db=db)

    async def get_admin_detail(self, product_id: int) -> Product | None:
        """取得未刪除的商品與其分類、未刪除規格、圖片；覆寫已載入的狀態以反映同交易內的寫入。"""
        stmt = (
            select(self.model)
            .where(self.model.id == product_id, self.model.deleted_at.is_(None))
            .options(*self._admin_opts())
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def paginate_admin(
        self, *, category_id: int | None, is_listed: bool | None, page: int, per_page: int
    ) -> PaginationResult[Product]:
        """Admin 商品列表：含未上架，新建立的在前。"""
        conditions: list[ColumnElement[bool]] = [self.model.deleted_at.is_(None)]
        if category_id is not None:
            conditions.append(self.model.category_id == category_id)
        if is_listed is not None:
            conditions.append(self.model.is_listed.is_(is_listed))
        stmt = (
            select(self.model)
            .where(*conditions)
            .options(*self._admin_opts())
            .order_by(self.model.created_at.desc(), self.model.id.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_public_detail(self, product_id: int) -> Product | None:
        """取得前台可見的商品，只帶上架中的規格。"""
        stmt = (
            select(self.model)
            .where(self.model.id == product_id, *self._public_conditions())
            .options(*self._public_opts())
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def paginate_public(self, *, category_id: int | None, page: int, per_page: int) -> PaginationResult[Product]:
        """前台商品列表：只含可見商品，新建立的在前。"""
        conditions = self._public_conditions()
        if category_id is not None:
            conditions.append(self.model.category_id == category_id)
        stmt = (
            select(self.model)
            .where(*conditions)
            .options(*self._public_opts())
            .order_by(self.model.created_at.desc(), self.model.id.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _public_conditions() -> list[ColumnElement[bool]]:
        """前台可見：未刪除、已上架、分類啟用中，且至少有一筆上架中的規格。"""
        return [
            Product.deleted_at.is_(None),
            Product.is_listed.is_(True),
            Product.category.has(ProductCategory.is_active.is_(True)),
            Product.variants.any(and_(ProductVariant.deleted_at.is_(None), ProductVariant.is_listed.is_(True))),
        ]

    @staticmethod
    def _admin_opts() -> LoaderOptions:
        return (
            joinedload(Product.category),
            selectinload(Product.variants.and_(ProductVariant.deleted_at.is_(None))),
            selectinload(Product.images).joinedload(ProductImage.file_resource),
        )

    @staticmethod
    def _public_opts() -> LoaderOptions:
        return (
            joinedload(Product.category),
            selectinload(
                Product.variants.and_(ProductVariant.deleted_at.is_(None), ProductVariant.is_listed.is_(True))
            ),
            selectinload(Product.images).joinedload(ProductImage.file_resource),
        )
