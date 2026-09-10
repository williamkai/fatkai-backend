from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, FoodItemServiceDep, ManageOwnFoodItemImageUseCaseDep, require_module
from app.api.v1.docs.nutrition import food_item as food_item_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.nutrition.schemas.food_item_schema import (
    FoodCreate,
    FoodRead,
    FoodSearchParams,
    FoodSyncParams,
    FoodSyncRead,
    FoodUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FOOD_LIB))])


@router.get(
    "/",
    response_model=PageResponseSchema[FoodRead],
    summary=food_item_doc.SEARCH_SUMMARY,
    description=food_item_doc.SEARCH_DESC,
    responses=food_item_doc.SEARCH_RESPONSES,
)
async def search_foods(
    service: FoodItemServiceDep, current_user: CurrentUser, params: FoodSearchParams = Depends()
) -> PageResponseSchema[FoodRead]:
    result = await service.search_foods(user_id=current_user.user_id, params=params)
    return PageResponseSchema[FoodRead](data=result)


@router.get(
    "/sync",
    response_model=PageResponseSchema[FoodSyncRead],
    summary=food_item_doc.SYNC_SUMMARY,
    description=food_item_doc.SYNC_DESC,
    responses=food_item_doc.SYNC_RESPONSES,
)
async def sync_foods(
    service: FoodItemServiceDep,
    current_user: CurrentUser,
    params: FoodSyncParams = Depends(),
) -> PageResponseSchema[FoodSyncRead]:
    result = await service.sync_foods(user_id=current_user.user_id, params=params)
    return PageResponseSchema[FoodSyncRead](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.CREATE_SUMMARY,
    description=food_item_doc.CREATE_DESC,
    responses=food_item_doc.CREATE_RESPONSES,
)
async def create_food(
    service: FoodItemServiceDep,
    current_user: CurrentUser,
    data: FoodCreate,
) -> ResponseSchema[FoodRead]:
    new_food = await service.create_food(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[FoodRead](data=new_food)


@router.get(
    "/{food_id}",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.GET_SUMMARY,
    description=food_item_doc.GET_DESC,
    responses=food_item_doc.GET_RESPONSES,
)
async def get_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[FoodRead]:
    food = await service.get_food_by_id(food_id, current_user=current_user)
    return ResponseSchema[FoodRead](data=food)


@router.patch(
    "/{food_id}",
    response_model=ResponseSchema[FoodRead],
    summary=food_item_doc.UPDATE_SUMMARY,
    description=food_item_doc.UPDATE_DESC,
    responses=food_item_doc.UPDATE_RESPONSES,
)
async def update_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
    data: FoodUpdate,
) -> ResponseSchema[FoodRead]:
    updated_food = await service.update_food(food_id=food_id, current_user=current_user, obj_in=data)
    return ResponseSchema[FoodRead](data=updated_food)


@router.delete(
    "/{food_id}",
    response_model=ResponseSchema[bool],
    summary=food_item_doc.DELETE_SUMMARY,
    description=food_item_doc.DELETE_DESC,
    responses=food_item_doc.DELETE_RESPONSES,
)
async def delete_food(
    food_id: int,
    service: FoodItemServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_food(food_id=food_id, current_user=current_user)
    return ResponseSchema[bool](data=result)


@router.patch(
    "/{food_id}/image",
    response_model=ResponseSchema[FileUploadResponse],
    summary=food_item_doc.PATCH_IMAGE_SUMMARY,
    description=food_item_doc.PATCH_IMAGE_DESC,
    responses=food_item_doc.PATCH_IMAGE_RESPONSES,
    dependencies=[Depends(require_module(ModuleCode.FILES))],
)
async def patch_food_image(
    food_id: int,
    use_case: ManageOwnFoodItemImageUseCaseDep,
    current_user: CurrentUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    image = await use_case.patch_image(
        food_id=food_id, user_id=current_user.user_id, file=data.file, is_admin=current_user.is_admin
    )
    return ResponseSchema[FileUploadResponse](data=image)
