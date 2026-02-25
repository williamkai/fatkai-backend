from fastapi import APIRouter, Depends, Query
from app.api.dependencies import AdminServiceDep

# 引入 doc (如果要用 doc 檔，路徑可能要微調，或直接寫在 decorator)
from app.api.v1.docs import admin_doc
from app.schemas.admin_schema import UserReadAdmin, UserUpdateAdmin, UserSearchParams
from app.schemas.response import PageResponseSchema, ResponseSchema

router = APIRouter()

@router.get(
    "/",  # 注意：因為在主路由會 prefix /users，所以這裡變成 /
    response_model=PageResponseSchema[UserReadAdmin], # 👈 這裡換掉 Response Model
    summary=admin_doc.GET_USERS_SUMMARY,
    description=admin_doc.GET_USERS_DESC,
    responses=admin_doc.GET_USERS_RESPONSES
)
async def get_users(
    service: AdminServiceDep,
    params: UserSearchParams = Depends(),
):
    result = await service.get_users(params)
    return ResponseSchema(data=result)

@router.patch(
    "/{user_id}/status",
    response_model=ResponseSchema[UserReadAdmin],  # 👈 這裡也換掉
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
