from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.dependencies import OrderServiceDep
from app.api.v1.docs.admin import shop_order as order_doc
from app.features.shop.schemas.order_schema import (
    OrderAdminDetailRead,
    OrderAdminListRead,
    OrderAdminSearchParams,
    OrderShipCreate,
)
from app.shared.base_schema import PageData, ResponseSchema

router = APIRouter()
OrderNumberPath = Annotated[str, Path(min_length=1, max_length=32, pattern=r"^[A-Z0-9]+$")]


@router.get(
    "/",
    response_model=ResponseSchema[PageData[OrderAdminListRead]],
    summary=order_doc.LIST_SUMMARY,
    description=order_doc.LIST_DESC,
    responses=order_doc.LIST_RESPONSES,
)
async def list_orders(
    service: OrderServiceDep, query: Annotated[OrderAdminSearchParams, Query()]
) -> ResponseSchema[PageData[OrderAdminListRead]]:
    return ResponseSchema(data=await service.list_admin_orders(query))


@router.get(
    "/{order_number}",
    response_model=ResponseSchema[OrderAdminDetailRead],
    summary=order_doc.DETAIL_SUMMARY,
    description=order_doc.DETAIL_DESC,
    responses=order_doc.DETAIL_RESPONSES,
)
async def get_order(order_number: OrderNumberPath, service: OrderServiceDep) -> ResponseSchema[OrderAdminDetailRead]:
    return ResponseSchema(data=await service.get_admin_order(order_number))


@router.post(
    "/{order_number}/ship",
    response_model=ResponseSchema[OrderAdminDetailRead],
    summary=order_doc.SHIP_SUMMARY,
    description=order_doc.SHIP_DESC,
    responses=order_doc.SHIP_RESPONSES,
)
async def ship_order(
    order_number: OrderNumberPath, obj_in: OrderShipCreate, service: OrderServiceDep
) -> ResponseSchema[OrderAdminDetailRead]:
    return ResponseSchema(data=await service.ship_order(order_number, obj_in.tracking_number))


@router.post(
    "/{order_number}/complete",
    response_model=ResponseSchema[OrderAdminDetailRead],
    summary=order_doc.COMPLETE_SUMMARY,
    description=order_doc.COMPLETE_DESC,
    responses=order_doc.COMPLETE_RESPONSES,
)
async def complete_order(
    order_number: OrderNumberPath, service: OrderServiceDep
) -> ResponseSchema[OrderAdminDetailRead]:
    return ResponseSchema(data=await service.complete_order(order_number))
