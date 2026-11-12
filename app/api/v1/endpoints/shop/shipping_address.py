from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, ShippingAddressServiceDep
from app.api.v1.docs.shop import shipping_address as address_doc
from app.features.shop.schemas.shipping_address_schema import (
    ShippingAddressCreate,
    ShippingAddressQuery,
    ShippingAddressRead,
    ShippingAddressUpdate,
)
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[ShippingAddressRead]],
    summary=address_doc.LIST_SUMMARY,
    description=address_doc.LIST_DESC,
    responses=address_doc.LIST_RESPONSES,
)
async def list_shipping_addresses(
    current_user: CurrentUser, service: ShippingAddressServiceDep, query: Annotated[ShippingAddressQuery, Query()]
) -> ResponseSchema[list[ShippingAddressRead]]:
    return ResponseSchema(data=await service.list_addresses(current_user.user_id, query))


@router.post(
    "/",
    response_model=ResponseSchema[ShippingAddressRead],
    summary=address_doc.CREATE_SUMMARY,
    description=address_doc.CREATE_DESC,
    responses=address_doc.CREATE_RESPONSES,
)
async def create_shipping_address(
    obj_in: ShippingAddressCreate, current_user: CurrentUser, service: ShippingAddressServiceDep
) -> ResponseSchema[ShippingAddressRead]:
    return ResponseSchema(data=await service.create_address(current_user.user_id, obj_in))


@router.patch(
    "/{address_id}",
    response_model=ResponseSchema[ShippingAddressRead],
    summary=address_doc.PATCH_SUMMARY,
    description=address_doc.PATCH_DESC,
    responses=address_doc.PATCH_RESPONSES,
)
async def update_shipping_address(
    address_id: int, obj_in: ShippingAddressUpdate, current_user: CurrentUser, service: ShippingAddressServiceDep
) -> ResponseSchema[ShippingAddressRead]:
    return ResponseSchema(data=await service.update_address(current_user.user_id, address_id, obj_in))


@router.delete(
    "/{address_id}",
    response_model=ResponseSchema[bool],
    summary=address_doc.DELETE_SUMMARY,
    description=address_doc.DELETE_DESC,
    responses=address_doc.DELETE_RESPONSES,
)
async def delete_shipping_address(
    address_id: int, current_user: CurrentUser, service: ShippingAddressServiceDep
) -> ResponseSchema[bool]:
    return ResponseSchema(data=await service.delete_address(current_user.user_id, address_id))
