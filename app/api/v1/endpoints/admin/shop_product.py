from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentSuperUser, ProductServiceDep
from app.api.v1.docs.admin import shop_product as admin_doc
from app.features.shop.schemas.product_schema import (
    ProductAdminRead,
    ProductAdminSearchParams,
    ProductCreate,
    ProductUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[ProductAdminRead],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_products(
    service: ProductServiceDep, params: ProductAdminSearchParams = Depends()
) -> PageResponseSchema[ProductAdminRead]:
    result = await service.list_admin_products(params)
    return PageResponseSchema[ProductAdminRead](data=result)


@router.get(
    "/{product_id}",
    response_model=ResponseSchema[ProductAdminRead],
    summary=admin_doc.DETAIL_SUMMARY,
    description=admin_doc.DETAIL_DESC,
    responses=admin_doc.DETAIL_RESPONSES,
)
async def get_product(product_id: int, service: ProductServiceDep) -> ResponseSchema[ProductAdminRead]:
    result = await service.get_admin_product(product_id)
    return ResponseSchema[ProductAdminRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[ProductAdminRead],
    summary=admin_doc.CREATE_SUMMARY,
    description=admin_doc.CREATE_DESC,
    responses=admin_doc.CREATE_RESPONSES,
)
async def create_product(
    obj_in: ProductCreate, service: ProductServiceDep, current_user: CurrentSuperUser
) -> ResponseSchema[ProductAdminRead]:
    result = await service.create_product(current_user.user_id, obj_in)
    return ResponseSchema[ProductAdminRead](data=result)


@router.patch(
    "/{product_id}",
    response_model=ResponseSchema[ProductAdminRead],
    summary=admin_doc.PATCH_SUMMARY,
    description=admin_doc.PATCH_DESC,
    responses=admin_doc.PATCH_RESPONSES,
)
async def update_product(
    product_id: int, obj_in: ProductUpdate, service: ProductServiceDep, current_user: CurrentSuperUser
) -> ResponseSchema[ProductAdminRead]:
    result = await service.update_product(current_user.user_id, product_id, obj_in)
    return ResponseSchema[ProductAdminRead](data=result)


@router.delete(
    "/{product_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.DELETE_SUMMARY,
    description=admin_doc.DELETE_DESC,
    responses=admin_doc.DELETE_RESPONSES,
)
async def delete_product(product_id: int, service: ProductServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_product(product_id)
    return ResponseSchema[bool](data=result)
