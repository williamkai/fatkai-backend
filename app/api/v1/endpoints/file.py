# app/api/v1/endpoints/file.py
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.api.dependencies import CurrentUser, FileServiceDep
from app.api.dependencies.permissions import require_admin, require_module
from app.api.v1.docs import file_doc
from app.features.file.schemas.file_schema import (
    FileResourceRead,
    FileUploadInput,
    FileUploadResponse,
    PurgeOrphansResponse,
)
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()


@router.post(
    "/upload",
    response_model=ResponseSchema[FileUploadResponse],
    summary=file_doc.UPLOAD_SUMMARY,
    description=file_doc.UPLOAD_DESC,
    responses=file_doc.UPLOAD_RESPONSES,
    dependencies=[Depends(require_module(ModuleCode.FILES))],
)
async def upload_image(
    service: FileServiceDep,
    current_user: CurrentUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    result = await service.upload_file(user_id=current_user.user_id, file=data.file, resource_type=data.resource_type)
    return ResponseSchema[FileUploadResponse](data=result)


@router.get(
    "/",
    response_model=ResponseSchema[list[FileResourceRead]],
    summary=file_doc.LIST_SUMMARY,
    description=file_doc.LIST_DESC,
    responses=file_doc.LIST_RESPONSES,
    dependencies=[Depends(require_admin)],
)
async def list_files(
    service: FileServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[FileResourceRead]]:
    files = await service.list_files(user_id=None)
    return ResponseSchema[list[FileResourceRead]](data=files)


@router.delete(
    "/purge-orphans",
    response_model=ResponseSchema[PurgeOrphansResponse],
    summary=file_doc.PURGE_ORPHANS_SUMMARY,
    description=file_doc.PURGE_ORPHANS_DESC,
    responses=file_doc.PURGE_ORPHANS_RESPONSES,
    dependencies=[Depends(require_admin)],
)
async def purge_orphan_files(
    service: FileServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[PurgeOrphansResponse]:
    deleted_count = await service.purge_orphans(user_id=None)
    return ResponseSchema[PurgeOrphansResponse](data=PurgeOrphansResponse(deleted_count=deleted_count))


@router.delete(
    "/{file_id}",
    response_model=ResponseSchema[bool],
    summary=file_doc.DELETE_SUMMARY,
    description=file_doc.DELETE_DESC,
    responses=file_doc.DELETE_RESPONSES,
    dependencies=[Depends(require_admin)],
)
async def delete_file(
    file_id: int,
    service: FileServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_file(file_id=file_id, user_id=None)
    return ResponseSchema[bool](data=result)


@router.get(
    "/public/{filename}",
    summary=file_doc.SERVE_SUMMARY,
    description=file_doc.SERVE_DESC,
    responses=file_doc.SERVE_RESPONSES,
)
async def serve_file(filename: str, service: FileServiceDep) -> FileResponse:
    file_path = service.get_local_file_path(filename)
    return FileResponse(path=file_path)
