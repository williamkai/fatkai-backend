from fastapi import APIRouter, Depends, Query

from app.api.dependencies import (
    CurrentSuperUser,
    FoodItemServiceDep,
    ImportFoodCatalogUseCaseDep,
    ManagePublicFoodItemImageUseCaseDep,
)
from app.api.v1.docs.admin import food_item as admin_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.nutrition.schemas.food_import_schema import FoodImportRequest, FoodImportResult
from app.features.nutrition.schemas.food_item_schema import (
    AdminFoodSearchParams,
    FoodImageBulkSyncResult,
    FoodImageSyncResult,
    FoodRead,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[FoodRead],
    summary=admin_doc.LIST_SUMMARY,
    description=admin_doc.LIST_DESC,
    responses=admin_doc.LIST_RESPONSES,
)
async def list_food_items(
    service: FoodItemServiceDep,
    params: AdminFoodSearchParams = Depends(),
) -> PageResponseSchema[FoodRead]:
    result = await service.search_food_items_for_admin(params)
    return PageResponseSchema[FoodRead](data=result)


@router.patch(
    "/{food_id}/image",
    response_model=ResponseSchema[FileUploadResponse],
    summary=admin_doc.PATCH_IMAGE_SUMMARY,
    description=admin_doc.PATCH_IMAGE_DESC,
    responses=admin_doc.PATCH_IMAGE_RESPONSES,
)
async def patch_food_item_image(
    food_id: int,
    use_case: ManagePublicFoodItemImageUseCaseDep,
    current_user: CurrentSuperUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    image = await use_case.patch_image(food_id=food_id, actor_user_id=current_user.user_id, file=data.file)
    return ResponseSchema[FileUploadResponse](data=image)


@router.post(
    "/{food_id}/image/sync-forks",
    response_model=ResponseSchema[FoodImageSyncResult],
    summary=admin_doc.SYNC_IMAGE_SUMMARY,
    description=admin_doc.SYNC_IMAGE_DESC,
    responses=admin_doc.SYNC_IMAGE_RESPONSES,
)
async def sync_food_item_image_to_forks(
    food_id: int,
    use_case: ManagePublicFoodItemImageUseCaseDep,
) -> ResponseSchema[FoodImageSyncResult]:
    result = await use_case.sync_empty_forks(food_id)
    return ResponseSchema[FoodImageSyncResult](data=result)


@router.post(
    "/image/sync-forks",
    response_model=ResponseSchema[FoodImageBulkSyncResult],
    summary=admin_doc.BULK_SYNC_IMAGE_SUMMARY,
    description=admin_doc.BULK_SYNC_IMAGE_DESC,
    responses=admin_doc.BULK_SYNC_IMAGE_RESPONSES,
)
async def bulk_sync_food_item_images_to_forks(
    use_case: ManagePublicFoodItemImageUseCaseDep,
    dry_run: bool = Query(False, description="true 時僅預覽統計，不寫入"),
) -> ResponseSchema[FoodImageBulkSyncResult]:
    result = await use_case.sync_all_empty_forks(dry_run)
    return ResponseSchema[FoodImageBulkSyncResult](data=result)


@router.post(
    "/import",
    response_model=ResponseSchema[FoodImportResult],
    summary=admin_doc.IMPORT_SUMMARY,
    description=admin_doc.IMPORT_DESC,
    responses=admin_doc.IMPORT_RESPONSES,
)
async def import_food_catalog(
    obj_in: FoodImportRequest,
    use_case: ImportFoodCatalogUseCaseDep,
    current_user: CurrentSuperUser,
) -> ResponseSchema[FoodImportResult]:
    result = await use_case.execute(admin_user_id=current_user.user_id, request=obj_in)
    return ResponseSchema[FoodImportResult](data=result)
