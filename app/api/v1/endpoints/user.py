# app/api/v1/endpoints/user.py
from fastapi import APIRouter

# 👇 引用整理好的依賴
from app.api.dependencies import CurrentUser, EmailVerificationServiceDep, UserServiceDep

# 👇 引用整理好的文件
from app.api.v1.docs import user_doc
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import (
    AvailableModuleRead,
    ModuleApplyResult,
    UserCreate,
    UserProfileUpdate,
    UserRead,
)

router = APIRouter()


@router.post(
    "/",
    response_model=ResponseSchema[dict[str, str]],
    summary=user_doc.REGISTER_SUMMARY,
    description=user_doc.REGISTER_DESC,
    responses=user_doc.REGISTER_RESPONSES,
)
async def register(user_in: UserCreate, service: EmailVerificationServiceDep) -> ResponseSchema[dict[str, str]]:
    new_user = await service.register_user_with_email_verification(user_in)
    return ResponseSchema(data=new_user)


# =========================
#  個人資料管理
# =========================
@router.get(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.GET_ME_SUMMARY,
    description=user_doc.GET_ME_DESC,
    responses=user_doc.GET_ME_RESPONSES,
)
async def get_me(service: UserServiceDep, current_user: CurrentUser) -> ResponseSchema[UserRead]:
    user = await service.get_me(current_user.id)
    return ResponseSchema(data=user)


@router.patch(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.UPDATE_ME_SUMMARY,
    description=user_doc.UPDATE_ME_DESC,
    responses=user_doc.UPDATE_ME_RESPONSES,
)
async def update_me(
    data: UserProfileUpdate, service: UserServiceDep, current_user: CurrentUser
) -> ResponseSchema[UserRead]:
    updated_user = await service.update_me(current_user, data)
    return ResponseSchema(data=updated_user)


# =========================
#  模組廣場 (Self-Service)
# =========================
@router.get(
    "/modules",
    response_model=ResponseSchema[list[AvailableModuleRead]],
    summary=user_doc.MODULES_SUMMARY,
    description=user_doc.MODULES_DESC,
    responses=user_doc.MODULES_RESPONSES,
)
async def get_my_modules(
    service: UserServiceDep, current_user: CurrentUser
) -> ResponseSchema[list[AvailableModuleRead]]:
    result = await service.get_available_modules(current_user)
    return ResponseSchema(data=result)


@router.post(
    "/modules/{module_code}/apply",
    response_model=ResponseSchema[ModuleApplyResult],
    summary=user_doc.APPLY_SUMMARY,
    description=user_doc.APPLY_DESC,
    responses=user_doc.APPLY_RESPONSES,
)
async def apply_module(
    module_code: str, service: UserServiceDep, current_user: CurrentUser
) -> ResponseSchema[ModuleApplyResult]:
    result = await service.apply_module(current_user, module_code)
    return ResponseSchema(data=result)
