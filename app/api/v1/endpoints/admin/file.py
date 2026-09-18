from fastapi import APIRouter, Depends

from app.api.dependencies import (
    AdminFileUseCaseDep,
    CurrentUser,
)
from app.api.v1.docs.admin import file as file_docs
from app.features.file.schemas.file_schema import MediaUploadInput
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.file.schemas import (
    FileAdminSearchParams,
    FilePurposeUpdate,
    FileResourceRead,
    PurgeOrphansResponse,
)

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[FileResourceRead],
    summary=file_docs.LIST_SUMMARY,
    description=file_docs.LIST_DESC,
    responses=file_docs.LIST_RESPONSES,
)
async def list_files(
    use_case: AdminFileUseCaseDep,
    params: FileAdminSearchParams = Depends(),
) -> PageResponseSchema[FileResourceRead]:
    result = await use_case.list_admin_files(params)
    return PageResponseSchema[FileResourceRead](data=result)


@router.post(
    "/upload",
    response_model=ResponseSchema[FileResourceRead],
    summary=file_docs.UPLOAD_SUMMARY,
    description=file_docs.UPLOAD_DESC,
    responses=file_docs.UPLOAD_RESPONSES,
)
async def upload_library_file(
    use_case: AdminFileUseCaseDep,
    current_user: CurrentUser,
    data: MediaUploadInput = Depends(),
) -> ResponseSchema[FileResourceRead]:
    result = await use_case.upload_library_file(user_id=current_user.user_id, file=data.file)
    return ResponseSchema[FileResourceRead](data=result)


@router.delete(
    "/purge-orphans",
    response_model=ResponseSchema[PurgeOrphansResponse],
    summary=file_docs.PURGE_ORPHANS_SUMMARY,
    description=file_docs.PURGE_ORPHANS_DESC,
    responses=file_docs.PURGE_ORPHANS_RESPONSES,
)
async def purge_orphan_files(
    use_case: AdminFileUseCaseDep,
) -> ResponseSchema[PurgeOrphansResponse]:
    deleted_count = await use_case.purge_orphans(user_id=None)
    return ResponseSchema[PurgeOrphansResponse](data=PurgeOrphansResponse(deleted_count=deleted_count))


@router.delete(
    "/{file_id}",
    response_model=ResponseSchema[bool],
    summary=file_docs.DELETE_SUMMARY,
    description=file_docs.DELETE_DESC,
    responses=file_docs.DELETE_RESPONSES,
)
async def delete_file(
    file_id: int,
    use_case: AdminFileUseCaseDep,
) -> ResponseSchema[bool]:
    result = await use_case.delete_file(file_id=file_id, user_id=None)
    return ResponseSchema[bool](data=result)


@router.patch(
    "/{file_id}",
    response_model=ResponseSchema[FileResourceRead],
    summary=file_docs.UPDATE_PURPOSE_SUMMARY,
    description=file_docs.UPDATE_PURPOSE_DESC,
    responses=file_docs.UPDATE_PURPOSE_RESPONSES,
)
async def update_file_purpose(
    file_id: int,
    payload: FilePurposeUpdate,
    use_case: AdminFileUseCaseDep,
) -> ResponseSchema[FileResourceRead]:
    result = await use_case.update_purpose(file_id=file_id, purpose=payload.purpose)
    return ResponseSchema[FileResourceRead](data=result)
