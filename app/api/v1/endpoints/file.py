# app/api/v1/endpoints/file.py
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.api.dependencies import CurrentUser, FileServiceDep
from app.api.dependencies.permissions import require_module
from app.api.v1.docs import file_doc
from app.core.constants import ModuleCode
from app.schemas.base import ResponseSchema
from app.schemas.file_schema import FileUploadInput, FileUploadResponse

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
    "/public/{filename}",
    summary=file_doc.SERVE_SUMMARY,
    description=file_doc.SERVE_DESC,
    responses=file_doc.SERVE_RESPONSES,
)
async def serve_file(filename: str, service: FileServiceDep) -> FileResponse:
    file_path = service.get_local_file_path(filename)
    return FileResponse(path=file_path)
