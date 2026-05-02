from fastapi import APIRouter, Depends

from app.api.dependencies import AdminServiceDep
from app.api.v1.docs import admin_doc
from app.features.user.schemas.admin_schema import (
    ModuleAccessInput,
    ModuleAccessSearchParams,
    SystemModuleCreate,
    SystemModuleRead,
    SystemModuleUpdate,
    UserModuleAccessRead,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


# ---------------------------------------------------------
# 系統模組管理 (System Modules)
# ---------------------------------------------------------
@router.get(
    "",
    response_model=ResponseSchema[list[SystemModuleRead]],
    summary=admin_doc.MODULES_SUMMARY,
    description=admin_doc.MODULES_DESC,
    responses=admin_doc.MODULES_RESPONSES,
)
async def get_modules(service: AdminServiceDep) -> ResponseSchema[list[SystemModuleRead]]:
    modules = await service.get_all_modules()
    return ResponseSchema[list[SystemModuleRead]](data=modules)


@router.post(
    "",
    response_model=ResponseSchema[SystemModuleRead],
    summary=admin_doc.MODULE_CREATE_SUMMARY,
    description=admin_doc.MODULE_CREATE_DESC,
    responses=admin_doc.MODULE_CREATE_RESPONSES,
)
async def create_module(data: SystemModuleCreate, service: AdminServiceDep) -> ResponseSchema[SystemModuleRead]:
    module = await service.init_module(data)
    return ResponseSchema[SystemModuleRead](data=module)


@router.patch(
    "/{module_id}",
    response_model=ResponseSchema[SystemModuleRead],
    summary=admin_doc.MODULE_UPDATE_SUMMARY,
    description=admin_doc.MODULE_UPDATE_DESC,
    responses=admin_doc.MODULE_UPDATE_RESPONSES,
)
async def update_module(
    module_id: int, data: SystemModuleUpdate, service: AdminServiceDep
) -> ResponseSchema[SystemModuleRead]:
    module = await service.update_module(module_id, data)
    return ResponseSchema[SystemModuleRead](data=module)


@router.delete(
    "/{module_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.MODULE_DELETE_SUMMARY,
    description=admin_doc.MODULE_DELETE_DESC,
    responses=admin_doc.MODULE_DELETE_RESPONSES,
)
async def delete_module(module_id: int, service: AdminServiceDep) -> ResponseSchema[bool]:
    result = await service.delete_module(module_id)
    return ResponseSchema[bool](data=result)


# ---------------------------------------------------------
# 使用者授權管理 (User Access)
# ---------------------------------------------------------
@router.get(
    "/users/{user_id}/modules",
    response_model=ResponseSchema[list[UserModuleAccessRead]],
    summary=admin_doc.USER_ACCESS_SUMMARY,
    description=admin_doc.USER_ACCESS_DESC,
    responses=admin_doc.USER_ACCESS_RESPONSES,
)
async def get_user_modules(user_id: int, service: AdminServiceDep) -> ResponseSchema[list[UserModuleAccessRead]]:
    records = await service.get_user_access_records(user_id)
    return ResponseSchema[list[UserModuleAccessRead]](data=records)


@router.post(
    "/users/{user_id}/modules/grant",
    response_model=ResponseSchema[UserModuleAccessRead],
    summary=admin_doc.GRANT_SUMMARY,
    description=admin_doc.GRANT_DESC,
    responses=admin_doc.GRANT_RESPONSES,
)
async def grant_user_module(
    user_id: int,
    service: AdminServiceDep,
    module_code: ModuleAccessInput,
) -> ResponseSchema[UserModuleAccessRead]:
    result = await service.grant_module_access(user_id=user_id, obj_in=module_code)
    return ResponseSchema[UserModuleAccessRead](data=result)


@router.post(
    "/users/{user_id}/modules/revoke",
    response_model=ResponseSchema[UserModuleAccessRead],
    summary=admin_doc.REVOKE_SUMMARY,
    description=admin_doc.REVOKE_DESC,
    responses=admin_doc.REVOKE_RESPONSES,
)
async def revoke_user_module(
    user_id: int,
    service: AdminServiceDep,
    module_code: ModuleAccessInput,
) -> ResponseSchema[UserModuleAccessRead]:
    result = await service.revoke_module_access(user_id, module_code)
    return ResponseSchema[UserModuleAccessRead](data=result)


@router.get(
    "/access-logs",
    response_model=PageResponseSchema[UserModuleAccessRead],
    summary=admin_doc.ACCESS_LOGS_SUMMARY,
    description=admin_doc.ACCESS_LOGS_DESC,
    responses=admin_doc.ACCESS_LOGS_RESPONSES,
)
async def search_access_logs(
    service: AdminServiceDep,
    params: ModuleAccessSearchParams = Depends(),
) -> PageResponseSchema[UserModuleAccessRead]:
    result = await service.search_access_records(params)
    return PageResponseSchema[UserModuleAccessRead](data=result)
