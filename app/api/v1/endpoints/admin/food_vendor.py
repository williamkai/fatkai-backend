from fastapi import APIRouter

from app.api.dependencies import FoodVendorServiceDep
from app.api.v1.docs.admin import food_vendor as admin_doc
from app.features.nutrition.schemas.food_vendor_schema import FoodVendorCreate, FoodVendorRead, FoodVendorUpdate
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[FoodVendorRead]],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_food_vendors(service: FoodVendorServiceDep) -> ResponseSchema[list[FoodVendorRead]]:
    result = await service.list_vendors(include_inactive=True)
    return ResponseSchema[list[FoodVendorRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[FoodVendorRead],
    summary=admin_doc.CREATE_SUMMARY,
    description=admin_doc.CREATE_DESC,
    responses=admin_doc.CREATE_RESPONSES,
)
async def create_food_vendor(obj_in: FoodVendorCreate, service: FoodVendorServiceDep) -> ResponseSchema[FoodVendorRead]:
    result = await service.create_vendor(obj_in)
    return ResponseSchema[FoodVendorRead](data=result)


@router.patch(
    "/{vendor_id}",
    response_model=ResponseSchema[FoodVendorRead],
    summary=admin_doc.PATCH_SUMMARY,
    description=admin_doc.PATCH_DESC,
    responses=admin_doc.PATCH_RESPONSES,
)
async def update_food_vendor(
    vendor_id: int, obj_in: FoodVendorUpdate, service: FoodVendorServiceDep
) -> ResponseSchema[FoodVendorRead]:
    result = await service.update_vendor(vendor_id, obj_in)
    return ResponseSchema[FoodVendorRead](data=result)


@router.delete(
    "/{vendor_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.DELETE_SUMMARY,
    description=admin_doc.DELETE_DESC,
    responses=admin_doc.DELETE_RESPONSES,
)
async def delete_food_vendor(vendor_id: int, service: FoodVendorServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_vendor(vendor_id)
    return ResponseSchema[bool](data=result)
