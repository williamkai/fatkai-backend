from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CurrentUser,
    DeleteImageTransformUseCaseDep,
    ImageTransformCreateRateLimitDep,
    ImageTransformServiceDep,
    require_module,
)
from app.api.v1.docs import image_transform_doc
from app.features.image_transform.schemas.image_transform_schema import (
    ImageTransformCreateInput,
    ImageTransformListParams,
    ImageTransformOptions,
    ImageTransformRead,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter(dependencies=[Depends(require_module(ModuleCode.IMAGE_TOON))])


@router.get(
    "/options",
    response_model=ResponseSchema[ImageTransformOptions],
    summary=image_transform_doc.OPTIONS_SUMMARY,
    description=image_transform_doc.OPTIONS_DESC,
    responses=image_transform_doc.OPTIONS_RESPONSES,
)
async def get_image_transform_options(
    service: ImageTransformServiceDep,
    _: CurrentUser,
) -> ResponseSchema[ImageTransformOptions]:
    result = await service.get_options()
    return ResponseSchema[ImageTransformOptions](data=result)


@router.post(
    "",
    response_model=ResponseSchema[ImageTransformRead],
    summary=image_transform_doc.CREATE_SUMMARY,
    description=image_transform_doc.CREATE_DESC,
    responses=image_transform_doc.CREATE_RESPONSES,
)
async def create_image_transform(
    service: ImageTransformServiceDep,
    current_user: CurrentUser,
    _: ImageTransformCreateRateLimitDep,
    data: ImageTransformCreateInput = Depends(),
) -> ResponseSchema[ImageTransformRead]:
    result = await service.create_job(
        user_id=current_user.user_id, file=data.file, style_id=data.style_id, overrides=data.overrides
    )
    return ResponseSchema[ImageTransformRead](data=result)


@router.delete(
    "/{job_id}",
    response_model=ResponseSchema[bool],
    summary=image_transform_doc.DELETE_SUMMARY,
    description=image_transform_doc.DELETE_DESC,
    responses=image_transform_doc.DELETE_RESPONSES,
)
async def delete_image_transform(
    job_id: int,
    use_case: DeleteImageTransformUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await use_case.execute(job_id, current_user.user_id)
    return ResponseSchema[bool](data=result)


@router.get(
    "",
    response_model=PageResponseSchema[ImageTransformRead],
    summary=image_transform_doc.LIST_SUMMARY,
    description=image_transform_doc.LIST_DESC,
    responses=image_transform_doc.LIST_RESPONSES,
)
async def list_image_transforms(
    service: ImageTransformServiceDep,
    current_user: CurrentUser,
    params: ImageTransformListParams = Depends(),
) -> PageResponseSchema[ImageTransformRead]:
    result = await service.list_jobs(current_user.user_id, params)
    return PageResponseSchema[ImageTransformRead](data=result)


@router.get(
    "/{job_id}",
    response_model=ResponseSchema[ImageTransformRead],
    summary=image_transform_doc.DETAIL_SUMMARY,
    description=image_transform_doc.DETAIL_DESC,
    responses=image_transform_doc.DETAIL_RESPONSES,
)
async def get_image_transform(
    job_id: int,
    service: ImageTransformServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[ImageTransformRead]:
    result = await service.get_job(job_id, current_user.user_id)
    return ResponseSchema[ImageTransformRead](data=result)
