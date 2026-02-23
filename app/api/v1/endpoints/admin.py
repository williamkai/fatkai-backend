# app/api/v1/endpoints/admin.py
from fastapi import APIRouter, Body, Depends, Query

from app.api.dependencies import AdminServiceDep
from app.api.dependencies.auth import get_current_superuser
from app.api.v1.docs import admin_doc
from app.schemas.admin_schema import (
    SystemModuleCreate,
    SystemModuleRead,
    SystemModuleUpdate,
    UserModuleAccessRead,
    UserReadAdmin,
    UserUpdateAdmin,
)
from app.schemas.response import PageResponseSchema, ResponseSchema

router = APIRouter(
    dependencies=[Depends(get_current_superuser)]
)


# =========================================================
# 使用者帳號管理 (User Management)
# =========================================================
@router.get(
    "/users",
    response_model=PageResponseSchema[UserReadAdmin], # 👈 這裡換掉 Response Model
    summary=admin_doc.GET_USERS_SUMMARY,
    description=admin_doc.GET_USERS_DESC,
    responses=admin_doc.GET_USERS_RESPONSES
)
async def get_users(
    service: AdminServiceDep,
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.get_users(page, size)
    return ResponseSchema(data=result)

@router.patch(
    "/users/{user_id}/status",
    response_model=ResponseSchema[UserReadAdmin], # 👈 這裡也換掉
    summary=admin_doc.UPDATE_STATUS_SUMMARY,
    description=admin_doc.UPDATE_STATUS_DESC,
    responses=admin_doc.UPDATE_STATUS_RESPONSES
)
async def update_user_status(
    user_id: int,
    user_in: UserUpdateAdmin,
    service: AdminServiceDep,
):
    user = await service.update_user_status(user_id, user_in)
    return ResponseSchema(data=user)


# ---------------------------------------------------------
# 系統模組管理 (System Modules)
# ---------------------------------------------------------
@router.get(
    "/modules",
    response_model=ResponseSchema[list[SystemModuleRead]],
    summary=admin_doc.MODULES_SUMMARY,
    description=admin_doc.MODULES_DESC,
    responses=admin_doc.MODULES_RESPONSES
)
async def get_modules(service: AdminServiceDep):
    modules = await service.get_all_modules()
    return ResponseSchema(data=modules)

@router.post(
    "/modules",
    response_model=ResponseSchema[SystemModuleRead],
    summary=admin_doc.MODULE_CREATE_SUMMARY,
    description=admin_doc.MODULE_CREATE_DESC,
    responses=admin_doc.MODULE_CREATE_RESPONSES
)
async def create_module(data: SystemModuleCreate, service: AdminServiceDep):
    module = await service.init_module(data)
    return ResponseSchema(data=module)

@router.patch(
    "/modules/{module_id}",
    response_model=ResponseSchema[SystemModuleRead],
    summary=admin_doc.MODULE_UPDATE_SUMMARY,
    description=admin_doc.MODULE_UPDATE_DESC,
    responses=admin_doc.MODULE_UPDATE_RESPONSES
)
async def update_module(module_id: int, data: SystemModuleUpdate, service: AdminServiceDep):
    module = await service.update_module(module_id, data)
    return ResponseSchema(data=module)

@router.delete(
    "/modules/{module_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.MODULE_DELETE_SUMMARY,
    description=admin_doc.MODULE_DELETE_DESC,
    responses=admin_doc.MODULE_DELETE_RESPONSES
)
async def delete_module(module_id: int, service: AdminServiceDep):
    result = await service.delete_module(module_id)
    return ResponseSchema(data=result)


# ---------------------------------------------------------
# 使用者授權管理 (User Access)
# ---------------------------------------------------------
@router.get(
    "/users/{user_id}/modules",
    response_model=ResponseSchema[list[UserModuleAccessRead]],
    summary=admin_doc.USER_ACCESS_SUMMARY,
    description=admin_doc.USER_ACCESS_DESC,
    responses=admin_doc.USER_ACCESS_RESPONSES
)
async def get_user_modules(user_id: int, service: AdminServiceDep):
    records = await service.get_user_access_records(user_id)
    return ResponseSchema(data=records)

@router.post(
    "/users/{user_id}/modules/grant",
    response_model=ResponseSchema[UserModuleAccessRead],
    summary=admin_doc.GRANT_SUMMARY,
    description=admin_doc.GRANT_DESC,
    responses=admin_doc.GRANT_RESPONSES
)
async def grant_user_module(
    user_id: int,
    service: AdminServiceDep,
    module_code: str = Body(..., embed=True, description="要開通的模組代碼 (如: diet)", examples=["diet"])
):
    result = await service.grant_module_access(user_id, module_code)
    return ResponseSchema(data=result)

@router.post(
    "/users/{user_id}/modules/revoke",
    response_model=ResponseSchema[UserModuleAccessRead],
    summary=admin_doc.REVOKE_SUMMARY,
    description=admin_doc.REVOKE_DESC,
    responses=admin_doc.REVOKE_RESPONSES
)
async def revoke_user_module(
    user_id: int,
    service: AdminServiceDep,
    module_code: str = Body(..., embed=True, description="要撤銷的模組代碼 (如: diet)", examples=["diet"])
):
    result = await service.revoke_module_access(user_id, module_code)
    return ResponseSchema(data=result)

@router.get(
    "/access-logs",
    response_model=PageResponseSchema[UserModuleAccessRead],
    summary=admin_doc.ACCESS_LOGS_SUMMARY,
    description=admin_doc.ACCESS_LOGS_DESC,
    responses=admin_doc.ACCESS_LOGS_RESPONSES
)
async def search_access_logs(  # noqa: PLR0913
    service: AdminServiceDep,
    keyword: str | None = Query(None, description="搜尋使用者 Email 或 Username"),
    module_code: str | None = Query(None, description="過濾模組代碼 (如: diet)"),
    status: str | None = Query(None, description="過濾狀態 (active, pending, rejected)"),
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.search_access_records(keyword, module_code, status, page, size)
    return ResponseSchema(data=result)
