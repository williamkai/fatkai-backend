from fastapi import APIRouter

from app.api.dependencies import AdminServiceDep
from app.api.v1.docs.admin import role as admin_doc
from app.features.user.schemas.admin_schema import UserRoleCreate, UserRoleRead, UserRoleUpdate
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[UserRoleRead]],
    summary=admin_doc.ROLE_LIST_SUMMARY,
    description=admin_doc.ROLE_LIST_DESC,
    responses=admin_doc.ROLE_LIST_RESPONSES,
)
async def get_roles(service: AdminServiceDep) -> ResponseSchema[list[UserRoleRead]]:
    result = await service.get_all_roles()
    return ResponseSchema[list[UserRoleRead]](data=result)


@router.post(
    "/",
    response_model=ResponseSchema[UserRoleRead],
    summary=admin_doc.ROLE_CREATE_SUMMARY,
    description=admin_doc.ROLE_CREATE_DESC,
    responses=admin_doc.ROLE_CREATE_RESPONSES,
)
async def create_role(service: AdminServiceDep, data: UserRoleCreate) -> ResponseSchema[UserRoleRead]:
    result = await service.create_role(data)
    return ResponseSchema[UserRoleRead](data=result)


@router.patch(
    "/{role_id}",
    response_model=ResponseSchema[UserRoleRead],
    summary=admin_doc.ROLE_UPDATE_SUMMARY,
    description=admin_doc.ROLE_UPDATE_DESC,
    responses=admin_doc.ROLE_UPDATE_RESPONSES,
)
async def update_role(service: AdminServiceDep, role_id: int, data: UserRoleUpdate) -> ResponseSchema[UserRoleRead]:
    result = await service.update_role(role_id, data)
    return ResponseSchema[UserRoleRead](data=result)


@router.delete(
    "/{role_id}",
    response_model=ResponseSchema[bool],
    summary=admin_doc.ROLE_DELETE_SUMMARY,
    description=admin_doc.ROLE_DELETE_DESC,
    responses=admin_doc.ROLE_DELETE_RESPONSES,
)
async def delete_role(service: AdminServiceDep, role_id: int) -> ResponseSchema[bool]:
    result = await service.delete_role(role_id)
    return ResponseSchema[bool](data=result)
