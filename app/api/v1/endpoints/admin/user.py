from fastapi import APIRouter, Depends

from app.api.dependencies import AdminPermissionChangeUseCaseDep, AdminServiceDep
from app.api.v1.docs.admin import user as admin_doc
from app.features.user.schemas.admin_schema import UserReadAdmin, UserSearchParams, UserUpdateAdmin
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=PageResponseSchema[UserReadAdmin],
    summary=admin_doc.GET_USERS_SUMMARY,
    description=admin_doc.GET_USERS_DESC,
    responses=admin_doc.GET_USERS_RESPONSES,
)
async def get_users(
    service: AdminServiceDep,
    params: UserSearchParams = Depends(),
) -> PageResponseSchema[UserReadAdmin]:
    result = await service.get_users(params)
    return PageResponseSchema[UserReadAdmin](data=result)


@router.patch(
    "/{user_id}/status",
    response_model=ResponseSchema[UserReadAdmin],
    summary=admin_doc.UPDATE_STATUS_SUMMARY,
    description=admin_doc.UPDATE_STATUS_DESC,
    responses=admin_doc.UPDATE_STATUS_RESPONSES,
)
async def update_user_status(
    user_id: int,
    user_in: UserUpdateAdmin,
    use_case: AdminPermissionChangeUseCaseDep,
) -> ResponseSchema[UserReadAdmin]:
    user = await use_case.update_user_status(user_id, user_in)
    return ResponseSchema[UserReadAdmin](data=user)
