from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, FoodCategoryServiceDep, require_module
from app.api.v1.docs.nutrition import food_category as food_category_doc
from app.features.nutrition.schemas.food_category_schema import FoodCategoryRead
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FOOD_LIB))])


@router.get(
    "/",
    response_model=ResponseSchema[list[FoodCategoryRead]],
    summary=food_category_doc.LIST_SUMMARY,
    description=food_category_doc.LIST_DESC,
    responses=food_category_doc.LIST_RESPONSES,
)
async def list_food_categories(
    service: FoodCategoryServiceDep, current_user: CurrentUser
) -> ResponseSchema[list[FoodCategoryRead]]:
    result = await service.list_categories(include_inactive=False)
    return ResponseSchema[list[FoodCategoryRead]](data=result)
