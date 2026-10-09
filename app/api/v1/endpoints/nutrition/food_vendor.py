from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, FoodVendorServiceDep, require_module
from app.api.v1.docs.nutrition import food_vendor as food_vendor_doc
from app.features.nutrition.schemas.food_vendor_schema import FoodVendorRead
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FOOD_LIB))])


@router.get(
    "/",
    response_model=ResponseSchema[list[FoodVendorRead]],
    summary=food_vendor_doc.LIST_SUMMARY,
    description=food_vendor_doc.LIST_DESC,
    responses=food_vendor_doc.LIST_RESPONSES,
)
async def list_food_vendors(
    service: FoodVendorServiceDep, current_user: CurrentUser
) -> ResponseSchema[list[FoodVendorRead]]:
    result = await service.list_vendors(include_inactive=False)
    return ResponseSchema[list[FoodVendorRead]](data=result)
