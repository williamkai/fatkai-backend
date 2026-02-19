# app/api/v1/endpoints/user.py
from fastapi import APIRouter, Query

from app.schemas.response import ResponseSchema, PageResponseSchema
from app.schemas.user_schema import UserCreate, UserRead, UserUpdateAdmin
# 👇 引用整理好的依賴
from app.api.dependencies import (
    UserServiceDep,
    CurrentSuperUser
)
# 👇 引用整理好的文件
from app.api.v1.docs import user_doc


router = APIRouter()

@router.post(
    "/",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.REGISTER_SUMMARY,
    description=user_doc.REGISTER_DESC,
    responses=user_doc.REGISTER_RESPONSES,
)
async def register(
    user_in: UserCreate,
    service: UserServiceDep
):
    new_user = await service.register_user(user_in)
    return ResponseSchema(data=new_user)


@router.get(
    "/",
    response_model=PageResponseSchema[UserRead],
    summary=user_doc.GET_USERS_SUMMARY,
    description=user_doc.GET_USERS_DESC,
    responses=user_doc.GET_USERS_RESPONSES,  # 🔥 記得加上這個，Swagger 才會顯示 403 錯誤
)
async def get_users(
    service: UserServiceDep,
    admin_user: CurrentSuperUser,
    page: int = Query(1, ge=1, description="頁碼"),
    size: int = Query(20, ge=1, le=100, description="每頁筆數"),
):
    result = await service.get_users(page, size)
    return ResponseSchema(data=result)


@router.patch(
    "/{user_id}/status",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.UPDATE_STATUS_SUMMARY,
    description=user_doc.UPDATE_STATUS_DESC,
    responses=user_doc.UPDATE_STATUS_RESPONSES, # 🔥 記得加上這個
)
async def update_user_status(
    user_id: int,
    user_in: UserUpdateAdmin,
    service: UserServiceDep,
    admin_user: CurrentSuperUser,
):
    user = await service.update_user_status(user_id, user_in)
    return ResponseSchema(data=user)