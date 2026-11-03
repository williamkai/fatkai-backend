from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, CustomerMenuServiceDep
from app.api.v1.docs.restaurant import sessions as sessions_doc
from app.features.restaurant.schemas.customer_menu_schema import (
    CustomerMealSessionListParams,
    CustomerMealSessionMenuRead,
    CustomerMealSessionRead,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[CustomerMealSessionRead],
    summary=sessions_doc.LIST_SUMMARY,
    description=sessions_doc.LIST_DESC,
    responses=sessions_doc.LIST_RESPONSES,
)
async def list_meal_sessions(
    service: CustomerMenuServiceDep,
    _: CurrentUser,
    params: CustomerMealSessionListParams = Depends(),
) -> PageResponseSchema[CustomerMealSessionRead]:
    result = await service.list_accepting_meal_sessions(params)
    return PageResponseSchema[CustomerMealSessionRead](data=result)


@router.get(
    "/{meal_session_id}",
    response_model=ResponseSchema[CustomerMealSessionMenuRead],
    summary=sessions_doc.MENU_SUMMARY,
    description=sessions_doc.MENU_DESC,
    responses=sessions_doc.MENU_RESPONSES,
)
async def get_meal_session_menu(
    meal_session_id: int, service: CustomerMenuServiceDep, _: CurrentUser
) -> ResponseSchema[CustomerMealSessionMenuRead]:
    result = await service.get_meal_session_menu(meal_session_id)
    return ResponseSchema[CustomerMealSessionMenuRead](data=result)
