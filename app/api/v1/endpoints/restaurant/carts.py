from fastapi import APIRouter

from app.api.dependencies import CartServiceDep, CurrentUser
from app.api.v1.docs.restaurant import carts as carts_doc
from app.features.restaurant.schemas.cart_schema import CartItemQuantityUpdate, CartRead, MyCartsRead
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.put(
    "/sessions/{meal_session_id}/cart/items/{meal_session_item_id}",
    response_model=ResponseSchema[CartRead | None],
    summary=carts_doc.SET_SUMMARY,
    description=carts_doc.SET_DESC,
    responses=carts_doc.SET_RESPONSES,
)
async def set_cart_item(
    meal_session_id: int,
    meal_session_item_id: int,
    obj_in: CartItemQuantityUpdate,
    service: CartServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[CartRead | None]:
    result = await service.set_item_quantity(
        current_user.user_id, meal_session_id, meal_session_item_id, obj_in.quantity
    )
    return ResponseSchema[CartRead | None](data=result)


@router.get(
    "/sessions/{meal_session_id}/cart",
    response_model=ResponseSchema[CartRead | None],
    summary=carts_doc.GET_SUMMARY,
    description=carts_doc.GET_DESC,
    responses=carts_doc.GET_RESPONSES,
)
async def get_cart(
    meal_session_id: int, service: CartServiceDep, current_user: CurrentUser
) -> ResponseSchema[CartRead | None]:
    result = await service.get_session_cart(current_user.user_id, meal_session_id)
    return ResponseSchema[CartRead | None](data=result)


@router.get(
    "/carts",
    response_model=ResponseSchema[MyCartsRead],
    summary=carts_doc.LIST_SUMMARY,
    description=carts_doc.LIST_DESC,
    responses=carts_doc.LIST_RESPONSES,
)
async def list_my_carts(service: CartServiceDep, current_user: CurrentUser) -> ResponseSchema[MyCartsRead]:
    result = await service.list_my_carts(current_user.user_id)
    return ResponseSchema[MyCartsRead](data=result)
