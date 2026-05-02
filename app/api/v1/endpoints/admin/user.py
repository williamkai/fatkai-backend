from fastapi import APIRouter, Depends

from app.api.dependencies import AdminServiceDep
from app.api.v1.docs import admin_doc
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.features.user.schemas.admin_schema import UserReadAdmin, UserSearchParams, UserUpdateAdmin

router = APIRouter()


@router.get(
    "/",  # 注意：因為在主路由會 prefix /users，所以這裡變成 /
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
    service: AdminServiceDep,
) -> ResponseSchema[UserReadAdmin]:
    user = await service.update_user_status(user_id, user_in)
    return ResponseSchema[UserReadAdmin](data=user)
