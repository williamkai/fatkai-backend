from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.api.dependencies import (
    AdminFileUseCaseDep,
    CurrentUser,
    FileServiceDep,
    get_current_superuser,
    require_module,
)
from app.api.v1.docs import file_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode
from app.use_cases.file.schemas import FileAdminSearchParams, FileResourceRead, PurgeOrphansResponse

# ─────────────────────────────────────────────────────────────────────────────
# 檔案 Router 分層
# _public_router（Public）/ _user_router（登入+FILES）/ _admin_router（SuperUser）；掛載於 /v1/files
# ─────────────────────────────────────────────────────────────────────────────
_public_router = APIRouter()
_user_router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FILES))])
_admin_router = APIRouter(dependencies=[Depends(get_current_superuser)])

# --- Public ---

# Public；回傳本機儲存靜態檔


@_public_router.get(
    "/public/{filename}",
    summary=file_doc.SERVE_SUMMARY,
    description=file_doc.SERVE_DESC,
    responses=file_doc.SERVE_RESPONSES,
)
async def serve_file(filename: str, service: FileServiceDep) -> FileResponse:
    file_path = service.get_local_file_path(filename)
    return FileResponse(path=file_path)


# --- 使用者（FILES 模組）---


@_user_router.post(
    "/upload",
    response_model=ResponseSchema[FileUploadResponse],
    summary=file_doc.UPLOAD_SUMMARY,
    description=file_doc.UPLOAD_DESC,
    responses=file_doc.UPLOAD_RESPONSES,
)
async def upload_image(
    service: FileServiceDep,
    current_user: CurrentUser,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    result = await service.upload_file(user_id=current_user.user_id, file=data.file, resource_type=data.resource_type)
    return ResponseSchema[FileUploadResponse](data=result)


# --- 管理員（SuperUser）---


@_admin_router.get(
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


@_admin_router.delete(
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


@_admin_router.delete(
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


router = APIRouter()
router.include_router(_public_router)
router.include_router(_user_router)
router.include_router(_admin_router)
