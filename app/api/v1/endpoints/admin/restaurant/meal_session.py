from fastapi import APIRouter, Depends

from app.api.dependencies import MealSessionServiceDep
from app.api.v1.docs.admin.restaurant import meal_session as meal_session_doc
from app.features.restaurant.schemas.meal_session_schema import (
    AdminMealSessionListParams,
    MealSessionCreate,
    MealSessionRead,
    MealSessionUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[MealSessionRead],
    summary=meal_session_doc.LIST_SUMMARY,
    description=meal_session_doc.LIST_DESC,
    responses=meal_session_doc.LIST_RESPONSES,
)
async def list_meal_sessions(
    service: MealSessionServiceDep,
    params: AdminMealSessionListParams = Depends(),
) -> PageResponseSchema[MealSessionRead]:
    result = await service.list_meal_sessions_for_admin(params)
    return PageResponseSchema[MealSessionRead](data=result)


@router.get(
    "/{meal_session_id}",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.GET_SUMMARY,
    description=meal_session_doc.GET_DESC,
    responses=meal_session_doc.GET_RESPONSES,
)
async def get_meal_session(meal_session_id: int, service: MealSessionServiceDep) -> ResponseSchema[MealSessionRead]:
    result = await service.get_meal_session(meal_session_id)
    return ResponseSchema[MealSessionRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.CREATE_SUMMARY,
    description=meal_session_doc.CREATE_DESC,
    responses=meal_session_doc.CREATE_RESPONSES,
)
async def create_meal_session(
    obj_in: MealSessionCreate, service: MealSessionServiceDep
) -> ResponseSchema[MealSessionRead]:
    result = await service.create_meal_session(obj_in)
    return ResponseSchema[MealSessionRead](data=result)


@router.patch(
    "/{meal_session_id}",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.PATCH_SUMMARY,
    description=meal_session_doc.PATCH_DESC,
    responses=meal_session_doc.PATCH_RESPONSES,
)
async def update_meal_session(
    meal_session_id: int, obj_in: MealSessionUpdate, service: MealSessionServiceDep
) -> ResponseSchema[MealSessionRead]:
    result = await service.update_meal_session(meal_session_id, obj_in)
    return ResponseSchema[MealSessionRead](data=result)


@router.delete(
    "/{meal_session_id}",
    response_model=ResponseSchema[bool],
    summary=meal_session_doc.DELETE_SUMMARY,
    description=meal_session_doc.DELETE_DESC,
    responses=meal_session_doc.DELETE_RESPONSES,
)
async def delete_meal_session(meal_session_id: int, service: MealSessionServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_meal_session(meal_session_id)
    return ResponseSchema[bool](data=result)


@router.post(
    "/{meal_session_id}/publish",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.PUBLISH_SUMMARY,
    description=meal_session_doc.PUBLISH_DESC,
    responses=meal_session_doc.PUBLISH_RESPONSES,
)
async def publish_meal_session(meal_session_id: int, service: MealSessionServiceDep) -> ResponseSchema[MealSessionRead]:
    result = await service.publish_meal_session(meal_session_id)
    return ResponseSchema[MealSessionRead](data=result)


@router.post(
    "/{meal_session_id}/close",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.CLOSE_SUMMARY,
    description=meal_session_doc.CLOSE_DESC,
    responses=meal_session_doc.CLOSE_RESPONSES,
)
async def close_meal_session(meal_session_id: int, service: MealSessionServiceDep) -> ResponseSchema[MealSessionRead]:
    result = await service.close_meal_session(meal_session_id)
    return ResponseSchema[MealSessionRead](data=result)


@router.post(
    "/{meal_session_id}/cancel",
    response_model=ResponseSchema[MealSessionRead],
    summary=meal_session_doc.CANCEL_SUMMARY,
    description=meal_session_doc.CANCEL_DESC,
    responses=meal_session_doc.CANCEL_RESPONSES,
)
async def cancel_meal_session(meal_session_id: int, service: MealSessionServiceDep) -> ResponseSchema[MealSessionRead]:
    result = await service.cancel_meal_session(meal_session_id)
    return ResponseSchema[MealSessionRead](data=result)
