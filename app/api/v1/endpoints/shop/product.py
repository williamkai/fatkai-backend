from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import ProductServiceDep, ShopPublicReadRateLimitDep
from app.api.v1.docs.shop import product as product_doc
from app.features.shop.schemas.product_schema import (
    ProductPublicListRead,
    ProductPublicRead,
    ProductPublicSearchParams,
    ProductVariantCartRead,
    ProductVariantLookupParams,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

# 全檔 Public；掛載於 /v1/shop/products

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[ProductPublicListRead],
    summary=product_doc.LIST_SUMMARY,
    description=product_doc.LIST_DESC,
    responses=product_doc.LIST_RESPONSES,
)
async def list_products(
    service: ProductServiceDep, _: ShopPublicReadRateLimitDep, params: ProductPublicSearchParams = Depends()
) -> PageResponseSchema[ProductPublicListRead]:
    result = await service.list_public_products(params)
    return PageResponseSchema[ProductPublicListRead](data=result)


@router.get(
    "/variants",
    response_model=ResponseSchema[list[ProductVariantCartRead]],
    summary=product_doc.VARIANT_LOOKUP_SUMMARY,
    description=product_doc.VARIANT_LOOKUP_DESC,
    responses=product_doc.VARIANT_LOOKUP_RESPONSES,
)
async def lookup_variants(
    service: ProductServiceDep,
    _: ShopPublicReadRateLimitDep,
    params: Annotated[ProductVariantLookupParams, Query()],
) -> ResponseSchema[list[ProductVariantCartRead]]:
    result = await service.lookup_public_variants(params)
    return ResponseSchema[list[ProductVariantCartRead]](data=result)


@router.get(
    "/{product_id}",
    response_model=ResponseSchema[ProductPublicRead],
    summary=product_doc.DETAIL_SUMMARY,
    description=product_doc.DETAIL_DESC,
    responses=product_doc.DETAIL_RESPONSES,
)
async def get_product(
    product_id: int, service: ProductServiceDep, _: ShopPublicReadRateLimitDep
) -> ResponseSchema[ProductPublicRead]:
    result = await service.get_public_product(product_id)
    return ResponseSchema[ProductPublicRead](data=result)
