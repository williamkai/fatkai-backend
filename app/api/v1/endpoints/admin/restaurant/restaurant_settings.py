from fastapi import APIRouter

from app.api.dependencies import RestaurantSettingsServiceDep
from app.api.v1.docs.admin.restaurant import restaurant_settings as settings_doc
from app.features.restaurant.schemas.restaurant_settings_schema import RestaurantSettingsRead, RestaurantSettingsUpdate
from app.shared.base_schema import ResponseSchema

router = APIRouter()


# 單一資源：路徑結尾不加斜線（issue #20 第 6 節）
@router.get(
    "",
    response_model=ResponseSchema[RestaurantSettingsRead],
    summary=settings_doc.GET_SUMMARY,
    description=settings_doc.GET_DESC,
    responses=settings_doc.GET_RESPONSES,
)
async def get_restaurant_settings(service: RestaurantSettingsServiceDep) -> ResponseSchema[RestaurantSettingsRead]:
    result = await service.get_settings()
    return ResponseSchema[RestaurantSettingsRead](data=result)


@router.patch(
    "",
    response_model=ResponseSchema[RestaurantSettingsRead],
    summary=settings_doc.PATCH_SUMMARY,
    description=settings_doc.PATCH_DESC,
    responses=settings_doc.PATCH_RESPONSES,
)
async def update_restaurant_settings(
    obj_in: RestaurantSettingsUpdate, service: RestaurantSettingsServiceDep
) -> ResponseSchema[RestaurantSettingsRead]:
    result = await service.update_settings(obj_in)
    return ResponseSchema[RestaurantSettingsRead](data=result)
