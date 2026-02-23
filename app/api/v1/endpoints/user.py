# app/api/v1/endpoints/user.py
from fastapi import APIRouter

# 👇 引用整理好的依賴
from app.api.dependencies import CurrentUser, UserServiceDep

# 👇 引用整理好的文件
from app.api.v1.docs import user_doc
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import (
    AvailableModuleRead,
    UserCreate,
    UserProfileUpdate,
    UserRead,
)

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

# =========================
#  個人資料管理
# =========================
@router.get(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.GET_ME_SUMMARY,          # 👈 替換
    description=user_doc.GET_ME_DESC,         # 👈 替換
    responses=user_doc.GET_ME_RESPONSES         # 👈 加入錯誤回應
)
async def get_me(service: UserServiceDep, current_user: CurrentUser):
    # 因為 current_user 已經包含大部分資料，但為了保險起見 (確保 Profile 是最新的)，
    # 我們還是呼叫 service 重撈一次
    user = await service.get_me(current_user.id)
    return ResponseSchema(data=user)

@router.patch(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.UPDATE_ME_SUMMARY,       # 👈 替換
    description=user_doc.UPDATE_ME_DESC,      # 👈 替換
    responses=user_doc.UPDATE_ME_RESPONSES         # 👈 加入錯誤回應
)
async def update_me(
    data: UserProfileUpdate,
    service: UserServiceDep,
    current_user: CurrentUser
):
    updated_user = await service.update_me(current_user, data)
    return ResponseSchema(data=updated_user)


# =========================
#  模組廣場 (Self-Service)
# =========================
@router.get(
    "/modules",
    response_model=ResponseSchema[list[AvailableModuleRead]],
    summary=user_doc.MODULES_SUMMARY,         # 👈 替換
    description=user_doc.MODULES_DESC,        # 👈 替換
    responses=user_doc.MODULES_RESPONSES
)
async def get_my_modules(service: UserServiceDep, current_user: CurrentUser):
    result = await service.get_available_modules(current_user)
    return ResponseSchema(data=result)

@router.post(
    "/modules/{module_code}/apply",
    response_model=ResponseSchema[str],
    summary=user_doc.APPLY_SUMMARY,           # 👈 替換
    description=user_doc.APPLY_DESC,          # 👈 替換
    responses=user_doc.APPLY_RESPONSES        # 👈 加入 404 錯誤
)
async def apply_module(
    module_code: str,
    service: UserServiceDep,
    current_user: CurrentUser
):
    msg = await service.apply_module(current_user, module_code)
    return ResponseSchema(message=msg)
