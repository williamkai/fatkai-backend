from fastapi import APIRouter, Request

from app.api.dependencies import (
    CurrentUser,
    EmailVerificationServiceDep,
    RegisterRateLimitDep,
    TurnstileServiceDep,
    UserServiceDep,
)
from app.api.v1.docs import user_doc
from app.core.setup.request_ip import get_client_ip
from app.features.user.schemas.user_schema import (
    AvailableModuleRead,
    ModuleApplyResult,
    UserCreate,
    UserProfileUpdate,
    UserRead,
)
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

# ─────────────────────────────────────────────────────────────────────────────
# User Router
# 混雜 Public 與需登入；掛載於 /v1/users
# ─────────────────────────────────────────────────────────────────────────────

router: APIRouter = APIRouter()

# Public；Turnstile 驗證後建立帳號並發驗證信


@router.post(
    "/register",
    response_model=ResponseSchema[dict[str, str]],
    summary=user_doc.REGISTER_SUMMARY,
    description=user_doc.REGISTER_DESC,
    responses=user_doc.REGISTER_RESPONSES,
)
async def register(
    request: Request,
    user_in: UserCreate,
    turnstile: TurnstileServiceDep,
    service: EmailVerificationServiceDep,
    _: RegisterRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    await turnstile.verify(token=user_in.turnstile_token, remote_ip=get_client_ip(request))
    new_user: dict[str, str] = await service.register_user_with_email_verification(user_in)
    return ResponseSchema[dict[str, str]](data=new_user)


# --- 個人資料 ---


@router.get(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=user_doc.GET_ME_SUMMARY,
    description=user_doc.GET_ME_DESC,
    responses=user_doc.GET_ME_RESPONSES,
)
async def get_me(service: UserServiceDep, current_user: CurrentUser) -> ResponseSchema[UserRead]:
    result = await service.get_me(user_id=current_user.user_id)
    return ResponseSchema[UserRead](data=result)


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
    result = await service.update_me(user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[UserRead](data=result)


# --- 模組申請 ---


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
    result = await service.get_available_modules(user_id=current_user.user_id)
    return ResponseSchema[list[AvailableModuleRead]](data=result)


@router.post(
    "/modules/{module_code}/apply",
    response_model=ResponseSchema[ModuleApplyResult],
    summary=user_doc.APPLY_SUMMARY,
    description=user_doc.APPLY_DESC,
    responses=user_doc.APPLY_RESPONSES,
)
async def apply_module(
    module_code: ModuleCode, service: UserServiceDep, current_user: CurrentUser
) -> ResponseSchema[ModuleApplyResult]:
    result = await service.apply_module(user_id=current_user.user_id, module_code=module_code)
    return ResponseSchema[ModuleApplyResult](data=result)
