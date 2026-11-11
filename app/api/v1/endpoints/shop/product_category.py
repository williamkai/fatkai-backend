from fastapi import APIRouter

from app.api.dependencies import ProductCategoryServiceDep, ShopPublicReadRateLimitDep
from app.api.v1.docs.shop import product_category as product_category_doc
from app.features.shop.schemas.product_category_schema import ProductCategoryRead
from app.shared.base_schema import ResponseSchema

# 全檔 Public；掛載於 /v1/shop/categories

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[ProductCategoryRead]],
    summary=product_category_doc.LIST_SUMMARY,
    description=product_category_doc.LIST_DESC,
    responses=product_category_doc.LIST_RESPONSES,
)
async def list_product_categories(
    service: ProductCategoryServiceDep, _: ShopPublicReadRateLimitDep
) -> ResponseSchema[list[ProductCategoryRead]]:
    result = await service.list_categories(include_inactive=False)
    return ResponseSchema[list[ProductCategoryRead]](data=result)
