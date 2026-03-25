# app/api/v1/endpoints/auth.py

from fastapi import APIRouter

from app.api.dependencies import EmailVerificationServiceDep
from app.api.dependencies.services import AuthServiceDep
from app.api.v1.docs import auth_doc
from app.schemas.auth_schema import (
    LoginRequest,
    RefreshTokenInput,
    ResendVerificationRequest,
    Token,
    VerifyEmailRequest,
)
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import UserRead

router = APIRouter()


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary=auth_doc.LOGIN_SUMMARY,
    description=auth_doc.LOGIN_DESC,
    responses=auth_doc.LOGIN_RESPONSES,
)
async def login(data: LoginRequest, service: AuthServiceDep) -> ResponseSchema[Token]:
    token_data = await service.login(data)
    return ResponseSchema(data=token_data)


@router.post(
    "/refresh",
    response_model=ResponseSchema[Token],
    summary=auth_doc.REFRESH_SUMMARY,
    description=auth_doc.REFRESH_DESC,
    responses=auth_doc.REFRESH_RESPONSES,
)
async def refresh_token(data: RefreshTokenInput, service: AuthServiceDep) -> ResponseSchema[Token]:
    token_data = await service.refresh_token(data)
    return ResponseSchema(data=token_data)


@router.post(
    "/verify-email",
    response_model=ResponseSchema[UserRead],
    summary=auth_doc.VERIFY_EMAIL_SUMMARY,
    description=auth_doc.VERIFY_EMAIL_DESC,
    responses=auth_doc.VERIFY_EMAIL_RESPONSES,
)
async def verify_email(data: VerifyEmailRequest, service: EmailVerificationServiceDep) -> ResponseSchema[UserRead]:
    user = await service.verify_email(data.token)
    return ResponseSchema(data=user)


@router.post(
    "/resend-verification",
    response_model=ResponseSchema[dict[str, str]],
    summary=auth_doc.RESEND_VERIFICATION_SUMMARY,
    description=auth_doc.RESEND_VERIFICATION_DESC,
    responses=auth_doc.RESEND_VERIFICATION_RESPONSES,
)
async def resend_verification(
    data: ResendVerificationRequest, service: EmailVerificationServiceDep
) -> ResponseSchema[dict[str, str]]:
    result = await service.resend_verification(data.email)
    return ResponseSchema(data=result)
