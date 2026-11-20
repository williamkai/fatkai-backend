from fastapi import APIRouter

from app.api.dependencies import ShippingMethodServiceDep
from app.api.v1.docs.admin import shop_shipping_method as shipping_doc
from app.features.shop.schemas.shipping_method_schema import (
    ShippingMethodCreate,
    ShippingMethodRead,
    ShippingMethodUpdate,
)
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[ShippingMethodRead]],
    summary=shipping_doc.LIST_SUMMARY,
    description=shipping_doc.LIST_DESC,
    responses=shipping_doc.LIST_RESPONSES,
)
async def list_shipping_methods(service: ShippingMethodServiceDep) -> ResponseSchema[list[ShippingMethodRead]]:
    return ResponseSchema(data=await service.list_methods(include_inactive=True))


@router.post(
    "/",
    response_model=ResponseSchema[ShippingMethodRead],
    summary=shipping_doc.CREATE_SUMMARY,
    description=shipping_doc.CREATE_DESC,
    responses=shipping_doc.CREATE_RESPONSES,
)
async def create_shipping_method(
    obj_in: ShippingMethodCreate, service: ShippingMethodServiceDep
) -> ResponseSchema[ShippingMethodRead]:
    return ResponseSchema(data=await service.create_method(obj_in))


@router.patch(
    "/{method_id}",
    response_model=ResponseSchema[ShippingMethodRead],
    summary=shipping_doc.PATCH_SUMMARY,
    description=shipping_doc.PATCH_DESC,
    responses=shipping_doc.PATCH_RESPONSES,
)
async def update_shipping_method(
    method_id: int, obj_in: ShippingMethodUpdate, service: ShippingMethodServiceDep
) -> ResponseSchema[ShippingMethodRead]:
    return ResponseSchema(data=await service.update_method(method_id, obj_in))


@router.delete(
    "/{method_id}",
    response_model=ResponseSchema[bool],
    summary=shipping_doc.DELETE_SUMMARY,
    description=shipping_doc.DELETE_DESC,
    responses=shipping_doc.DELETE_RESPONSES,
)
async def delete_shipping_method(method_id: int, service: ShippingMethodServiceDep) -> ResponseSchema[bool]:
    return ResponseSchema(data=await service.delete_method(method_id))
