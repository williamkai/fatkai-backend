from fastapi import APIRouter, Request

from app.api.dependencies import (
    EmailVerificationServiceDep,
    LoginRateLimitDep,
    ResendVerificationRateLimitDep,
    TurnstileServiceDep,
)
from app.api.dependencies.services import AuthServiceDep
from app.api.v1.docs import auth_doc
from app.core.request_ip import get_client_ip
from app.schemas.auth_schema import (
    LoginRequest,
    RefreshTokenInput,
    ResendVerificationRequest,
    Token,
    VerifyEmailRequest,
)
from app.schemas.base import ResponseSchema

router: APIRouter = APIRouter()


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary=auth_doc.LOGIN_SUMMARY,
    description=auth_doc.LOGIN_DESC,
    responses=auth_doc.LOGIN_RESPONSES,
)
async def login(
    request: Request,
    data: LoginRequest,
    turnstile: TurnstileServiceDep,
    service: AuthServiceDep,
    _: LoginRateLimitDep,
) -> ResponseSchema[Token]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    token_data = await service.login(data)
    return ResponseSchema[Token](data=token_data)


@router.post(
    "/refresh",
    response_model=ResponseSchema[Token],
    summary=auth_doc.REFRESH_SUMMARY,
    description=auth_doc.REFRESH_DESC,
    responses=auth_doc.REFRESH_RESPONSES,
)
async def refresh_token(data: RefreshTokenInput, service: AuthServiceDep) -> ResponseSchema[Token]:
    token_data = await service.refresh_token(data)
    return ResponseSchema[Token](data=token_data)


@router.post(
    "/verify-email",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.VERIFY_EMAIL_SUMMARY,
    description=auth_doc.VERIFY_EMAIL_DESC,
    responses=auth_doc.VERIFY_EMAIL_RESPONSES,
)
async def verify_email(
    data: VerifyEmailRequest, service: EmailVerificationServiceDep
) -> ResponseSchema[dict[str, str]]:
    result = await service.verify_email(data.token)
    return ResponseSchema[dict[str, str]](data=result)


@router.post(
    "/resend-verification",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.RESEND_VERIFICATION_SUMMARY,
    description=auth_doc.RESEND_VERIFICATION_DESC,
    responses=auth_doc.RESEND_VERIFICATION_RESPONSES,
)
async def resend_verification(
    request: Request,
    data: ResendVerificationRequest,
    turnstile: TurnstileServiceDep,
    service: EmailVerificationServiceDep,
    _: ResendVerificationRateLimitDep,
) -> ResponseSchema[dict[str, str]]:
    await turnstile.verify(token=data.turnstile_token, remote_ip=get_client_ip(request))
    result = await service.resend_verification(data.email)
    return ResponseSchema[dict[str, str]](data=result)
