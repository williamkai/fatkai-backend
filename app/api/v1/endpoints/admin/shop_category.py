from fastapi import APIRouter

from app.api.dependencies import ProductCategoryServiceDep
from app.api.v1.docs.admin import shop_category as admin_doc
from app.features.shop.schemas.product_category_schema import (
    ProductCategoryCreate,
    ProductCategoryRead,
    ProductCategoryUpdate,
)
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[ProductCategoryRead]],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_product_categories(service: ProductCategoryServiceDep) -> ResponseSchema[list[ProductCategoryRead]]:
    result = await service.list_categories(include_inactive=True)
    return ResponseSchema[list[ProductCategoryRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[ProductCategoryRead],
    summary=admin_doc.CREATE_SUMMARY,
    description=admin_doc.CREATE_DESC,
    responses=admin_doc.CREATE_RESPONSES,
)
async def create_product_category(
    obj_in: ProductCategoryCreate, service: ProductCategoryServiceDep
) -> ResponseSchema[ProductCategoryRead]:
    result = await service.create_category(obj_in)
    return ResponseSchema[ProductCategoryRead](data=result)


@router.patch(
    "/{category_id}",
    response_model=ResponseSchema[ProductCategoryRead],
    summary=admin_doc.PATCH_SUMMARY,
    description=admin_doc.PATCH_DESC,
    responses=admin_doc.PATCH_RESPONSES,
)
async def update_product_category(
    category_id: int, obj_in: ProductCategoryUpdate, service: ProductCategoryServiceDep
) -> ResponseSchema[ProductCategoryRead]:
    result = await service.update_category(category_id, obj_in)
    return ResponseSchema[ProductCategoryRead](data=result)


@router.delete(
    "/{category_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.DELETE_SUMMARY,
    description=admin_doc.DELETE_DESC,
    responses=admin_doc.DELETE_RESPONSES,
)
async def delete_product_category(category_id: int, service: ProductCategoryServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_category(category_id)
    return ResponseSchema[bool](data=result)
