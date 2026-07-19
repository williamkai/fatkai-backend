from fastapi import APIRouter, Depends

from app.api.dependencies import (
    AdminFileUseCaseDep,
)
from app.api.v1.docs.admin import file_doc
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.file.schemas import FileAdminSearchParams, FileResourceRead, PurgeOrphansResponse

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[FileResourceRead],
    summary=file_doc.LIST_SUMMARY,
    description=file_doc.LIST_DESC,
    responses=file_doc.LIST_RESPONSES,
)
async def list_files(
    use_case: AdminFileUseCaseDep,
    params: FileAdminSearchParams = Depends(),
) -> PageResponseSchema[FileResourceRead]:
    result = await use_case.list_admin_files(params)
    return PageResponseSchema[FileResourceRead](data=result)


@router.delete(
    "/purge-orphans",
    response_model=ResponseSchema[PurgeOrphansResponse],
    summary=file_doc.PURGE_ORPHANS_SUMMARY,
    description=file_doc.PURGE_ORPHANS_DESC,
    responses=file_doc.PURGE_ORPHANS_RESPONSES,
)
async def purge_orphan_files(
    use_case: AdminFileUseCaseDep,
) -> ResponseSchema[PurgeOrphansResponse]:
    deleted_count = await use_case.purge_orphans(user_id=None)
    return ResponseSchema[PurgeOrphansResponse](data=PurgeOrphansResponse(deleted_count=deleted_count))


@router.delete(
    "/{file_id}",
    response_model=ResponseSchema[bool],
    summary=file_doc.DELETE_SUMMARY,
    description=file_doc.DELETE_DESC,
    responses=file_doc.DELETE_RESPONSES,
)
async def delete_file(
    file_id: int,
    use_case: AdminFileUseCaseDep,
) -> ResponseSchema[bool]:
    result = await use_case.delete_file(file_id=file_id, user_id=None)
    return ResponseSchema[bool](data=result)
