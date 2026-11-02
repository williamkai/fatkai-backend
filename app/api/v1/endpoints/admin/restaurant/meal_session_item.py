from fastapi import APIRouter

from app.api.dependencies import MealSessionItemServiceDep
from app.api.v1.docs.admin.restaurant import meal_session_item as item_doc
from app.features.restaurant.schemas.meal_session_item_schema import (
    MealSessionItemCreate,
    MealSessionItemRead,
    MealSessionItemUpdate,
)
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[MealSessionItemRead]],
    summary=item_doc.LIST_SUMMARY,
    description=item_doc.LIST_DESC,
    responses=item_doc.LIST_RESPONSES,
)
async def list_meal_session_items(
    meal_session_id: int, service: MealSessionItemServiceDep
) -> ResponseSchema[list[MealSessionItemRead]]:
    result = await service.list_meal_session_items(meal_session_id)
    return ResponseSchema[list[MealSessionItemRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[MealSessionItemRead],
    summary=item_doc.CREATE_SUMMARY,
    description=item_doc.CREATE_DESC,
    responses=item_doc.CREATE_RESPONSES,
)
async def add_meal_session_item(
    meal_session_id: int, obj_in: MealSessionItemCreate, service: MealSessionItemServiceDep
) -> ResponseSchema[MealSessionItemRead]:
    result = await service.add_meal_session_item(meal_session_id, obj_in)
    return ResponseSchema[MealSessionItemRead](data=result)


@router.patch(
    "/{meal_session_item_id}",
    response_model=ResponseSchema[MealSessionItemRead],
    summary=item_doc.PATCH_SUMMARY,
    description=item_doc.PATCH_DESC,
    responses=item_doc.PATCH_RESPONSES,
)
async def update_meal_session_item(
    meal_session_id: int, meal_session_item_id: int, obj_in: MealSessionItemUpdate, service: MealSessionItemServiceDep
) -> ResponseSchema[MealSessionItemRead]:
    result = await service.update_meal_session_item(meal_session_id, meal_session_item_id, obj_in)
    return ResponseSchema[MealSessionItemRead](data=result)


@router.delete(
    "/{meal_session_item_id}",
    response_model=ResponseSchema[bool],
    summary=item_doc.DELETE_SUMMARY,
    description=item_doc.DELETE_DESC,
    responses=item_doc.DELETE_RESPONSES,
)
async def remove_meal_session_item(
    meal_session_id: int, meal_session_item_id: int, service: MealSessionItemServiceDep
) -> ResponseSchema[bool]:
    result = await service.remove_meal_session_item(meal_session_id, meal_session_item_id)
    return ResponseSchema[bool](data=result)
