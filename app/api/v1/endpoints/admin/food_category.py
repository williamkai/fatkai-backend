from fastapi import APIRouter

from app.api.dependencies import FoodCategoryServiceDep
from app.api.v1.docs.admin import food_category as admin_doc
from app.features.nutrition.schemas.food_category_schema import FoodCategoryCreate, FoodCategoryRead, FoodCategoryUpdate
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[FoodCategoryRead]],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_food_categories(service: FoodCategoryServiceDep) -> ResponseSchema[list[FoodCategoryRead]]:
    result = await service.list_categories(include_inactive=True)
    return ResponseSchema[list[FoodCategoryRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[FoodCategoryRead],
    summary=admin_doc.CREATE_SUMMARY,
    description=admin_doc.CREATE_DESC,
    responses=admin_doc.CREATE_RESPONSES,
)
async def create_food_category(
    obj_in: FoodCategoryCreate, service: FoodCategoryServiceDep
) -> ResponseSchema[FoodCategoryRead]:
    result = await service.create_category(obj_in)
    return ResponseSchema[FoodCategoryRead](data=result)


@router.patch(
    "/{category_id}",
    response_model=ResponseSchema[FoodCategoryRead],
    summary=admin_doc.PATCH_SUMMARY,
    description=admin_doc.PATCH_DESC,
    responses=admin_doc.PATCH_RESPONSES,
)
async def update_food_category(
    category_id: int, obj_in: FoodCategoryUpdate, service: FoodCategoryServiceDep
) -> ResponseSchema[FoodCategoryRead]:
    result = await service.update_category(category_id, obj_in)
    return ResponseSchema[FoodCategoryRead](data=result)


@router.delete(
    "/{category_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.DELETE_SUMMARY,
    description=admin_doc.DELETE_DESC,
    responses=admin_doc.DELETE_RESPONSES,
)
async def delete_food_category(category_id: int, service: FoodCategoryServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_category(category_id)
    return ResponseSchema[bool](data=result)
