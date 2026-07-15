from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentSuperUser, ManagePublicFoodItemImageUseCaseDep
from app.api.v1.docs.admin import food_item as admin_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.features.nutrition.schemas.food_item_schema import FoodImageSyncResult
from app.shared.base_schema import ResponseSchema

router = APIRouter()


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
    image = await use_case.patch_image(food_id=food_id, admin_user_id=current_user.user_id, file=data.file)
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
