from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentSuperUser, ImageTransformServiceDep, ImageTransformStyleServiceDep
from app.api.v1.docs.admin import image_transform as admin_doc
from app.features.image_transform.schemas.image_transform_schema import ImageTransformRead
from app.features.image_transform.schemas.model_inventory_schema import ImageTransformModelInventory
from app.features.image_transform.schemas.style_admin_schema import (
    ImageTransformStyleAdminRead,
    ImageTransformStyleCreate,
    ImageTransformStyleUpdate,
    ImageTransformTrialInput,
)
from app.shared.base_schema import ResponseSchema

router = APIRouter()

# --- 風格 ---


@router.get(
    "/styles",
    response_model=ResponseSchema[list[ImageTransformStyleAdminRead]],
    summary=admin_doc.STYLES_SUMMARY,
    description=admin_doc.STYLES_DESC,
    responses=admin_doc.STYLES_RESPONSES,
)
async def list_styles(service: ImageTransformStyleServiceDep) -> ResponseSchema[list[ImageTransformStyleAdminRead]]:
    result = await service.list_styles()
    return ResponseSchema[list[ImageTransformStyleAdminRead]](data=result)


@router.post(
    "/styles",
    response_model=ResponseSchema[ImageTransformStyleAdminRead],
    summary=admin_doc.STYLE_CREATE_SUMMARY,
    description=admin_doc.STYLE_CREATE_DESC,
    responses=admin_doc.STYLE_CREATE_RESPONSES,
)
async def create_style(
    data: ImageTransformStyleCreate, service: ImageTransformStyleServiceDep
) -> ResponseSchema[ImageTransformStyleAdminRead]:
    result = await service.create_style(data)
    return ResponseSchema[ImageTransformStyleAdminRead](data=result)


@router.patch(
    "/styles/{style_id}",
    response_model=ResponseSchema[ImageTransformStyleAdminRead],
    summary=admin_doc.STYLE_UPDATE_SUMMARY,
    description=admin_doc.STYLE_UPDATE_DESC,
    responses=admin_doc.STYLE_UPDATE_RESPONSES,
)
async def update_style(
    style_id: int, data: ImageTransformStyleUpdate, service: ImageTransformStyleServiceDep
) -> ResponseSchema[ImageTransformStyleAdminRead]:
    result = await service.update_style(style_id, data)
    return ResponseSchema[ImageTransformStyleAdminRead](data=result)


@router.delete(
    "/styles/{style_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.STYLE_DELETE_SUMMARY,
    description=admin_doc.STYLE_DELETE_DESC,
    responses=admin_doc.STYLE_DELETE_RESPONSES,
)
async def delete_style(style_id: int, service: ImageTransformStyleServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_style(style_id)
    return ResponseSchema[bool](data=result)


# --- 模型清單與試跑 ---


@router.get(
    "/models",
    response_model=ResponseSchema[ImageTransformModelInventory],
    summary=admin_doc.MODELS_SUMMARY,
    description=admin_doc.MODELS_DESC,
    responses=admin_doc.MODELS_RESPONSES,
)
async def get_model_inventory(service: ImageTransformStyleServiceDep) -> ResponseSchema[ImageTransformModelInventory]:
    result = await service.get_model_inventory()
    return ResponseSchema[ImageTransformModelInventory](data=result)


@router.post(
    "/trials",
    response_model=ResponseSchema[ImageTransformRead],
    summary=admin_doc.TRIAL_CREATE_SUMMARY,
    description=admin_doc.TRIAL_CREATE_DESC,
    responses=admin_doc.TRIAL_CREATE_RESPONSES,
)
async def create_trial(
    service: ImageTransformServiceDep,
    current_user: CurrentSuperUser,
    data: ImageTransformTrialInput = Depends(),
) -> ResponseSchema[ImageTransformRead]:
    result = await service.create_trial(user_id=current_user.user_id, file=data.file, params=data.params)
    return ResponseSchema[ImageTransformRead](data=result)
