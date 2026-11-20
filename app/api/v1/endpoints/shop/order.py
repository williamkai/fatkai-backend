from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.dependencies import (
    CheckoutUseCaseDep,
    CurrentUser,
    OrderServiceDep,
    PaymentServiceDep,
    ShopOrderCreateRateLimitDep,
    ShopPaymentStartRateLimitDep,
)
from app.api.v1.docs.shop import checkout as checkout_doc
from app.api.v1.docs.shop import order as order_doc
from app.api.v1.docs.shop import payment as payment_doc
from app.features.shop.schemas.checkout_schema import CheckoutCreate
from app.features.shop.schemas.order_schema import OrderDetailRead, OrderListRead, OrderSearchParams
from app.features.shop.schemas.payment_schema import PaymentStartRead
from app.shared.base_schema import PageData, ResponseSchema

router = APIRouter()
OrderNumberPath = Annotated[str, Path(min_length=1, max_length=32, pattern=r"^[A-Z0-9]+$")]


@router.post(
    "/",
    response_model=ResponseSchema[OrderDetailRead],
    summary=checkout_doc.CREATE_SUMMARY,
    description=checkout_doc.CREATE_DESC,
    responses=checkout_doc.CREATE_RESPONSES,
)
async def create_order(
    obj_in: CheckoutCreate, current_user: CurrentUser, use_case: CheckoutUseCaseDep, _: ShopOrderCreateRateLimitDep
) -> ResponseSchema[OrderDetailRead]:
    return ResponseSchema(data=await use_case.create_order(current_user.user_id, obj_in))


@router.get(
    "/",
    response_model=ResponseSchema[PageData[OrderListRead]],
    summary=order_doc.LIST_SUMMARY,
    description=order_doc.LIST_DESC,
    responses=order_doc.LIST_RESPONSES,
)
async def list_orders(
    current_user: CurrentUser, service: OrderServiceDep, query: Annotated[OrderSearchParams, Query()]
) -> ResponseSchema[PageData[OrderListRead]]:
    return ResponseSchema(data=await service.list_orders(current_user.user_id, query))


@router.get(
    "/{order_number}",
    response_model=ResponseSchema[OrderDetailRead],
    summary=order_doc.DETAIL_SUMMARY,
    description=order_doc.DETAIL_DESC,
    responses=order_doc.DETAIL_RESPONSES,
)
async def get_order(
    order_number: OrderNumberPath, current_user: CurrentUser, service: OrderServiceDep
) -> ResponseSchema[OrderDetailRead]:
    return ResponseSchema(data=await service.get_order(current_user.user_id, order_number))


@router.post(
    "/{order_number}/cancel",
    response_model=ResponseSchema[OrderDetailRead],
    summary=order_doc.CANCEL_SUMMARY,
    description=order_doc.CANCEL_DESC,
    responses=order_doc.CANCEL_RESPONSES,
)
async def cancel_order(
    order_number: OrderNumberPath, current_user: CurrentUser, service: OrderServiceDep
) -> ResponseSchema[OrderDetailRead]:
    return ResponseSchema(data=await service.cancel_order(current_user.user_id, order_number))


@router.post(
    "/{order_number}/payments",
    response_model=ResponseSchema[PaymentStartRead],
    summary=payment_doc.START_SUMMARY,
    description=payment_doc.START_DESC,
    responses=payment_doc.START_RESPONSES,
)
async def start_payment(
    order_number: OrderNumberPath,
    current_user: CurrentUser,
    service: PaymentServiceDep,
    _: ShopPaymentStartRateLimitDep,
) -> ResponseSchema[PaymentStartRead]:
    return ResponseSchema(data=await service.start_payment(current_user.user_id, order_number))
