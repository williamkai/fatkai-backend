from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.api.dependencies import (
    CurrentUser,
    FileServiceDep,
    FileUploadRateLimitDep,
    require_module,
)
from app.api.v1.docs import file_doc
from app.features.file.schemas.file_schema import FileUploadInput, FileUploadResponse
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

# ─────────────────────────────────────────────────────────────────────────────
# 檔案 Router 分層
# _public_router（Public）/ _user_router（登入+FILES）；掛載於 /v1/files；Admin 檔案端點見 endpoints/admin/file.py
# ─────────────────────────────────────────────────────────────────────────────
_public_router = APIRouter()
_user_router = APIRouter(dependencies=[Depends(require_module(ModuleCode.FILES))])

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
    _: FileUploadRateLimitDep,
    data: FileUploadInput = Depends(),
) -> ResponseSchema[FileUploadResponse]:
    result = await service.upload_file(user_id=current_user.user_id, file=data.file)
    return ResponseSchema[FileUploadResponse](data=result)


router = APIRouter()
router.include_router(_public_router)
router.include_router(_user_router)
