# app/api/v1/endpoints/auth.py
from typing import Annotated

from fastapi import APIRouter

from app.api.dependencies import CurrentUser
from app.api.v1.docs import auth_doc
from app.schemas.auth_schema import LoginRequest, Token, RefreshTokenInput
from app.schemas.response import ResponseSchema
from app.schemas.user_schema import UserRead
from app.api.dependencies.services import AuthServiceDep
router = APIRouter()


@router.post(
    "/login",
    response_model=ResponseSchema[Token],
    summary=auth_doc.LOGIN_SUMMARY,
    description=auth_doc.LOGIN_DESC,
    responses=auth_doc.LOGIN_RESPONSES,
)
async def login(data: LoginRequest, service: AuthServiceDep):
    token_data = await service.login(data)
    return ResponseSchema(data=token_data)


@router.get(
    "/me",
    response_model=ResponseSchema[UserRead],
    summary=auth_doc.ME_SUMMARY,
    description=auth_doc.ME_DESC,
    responses=auth_doc.ME_RESPONSES,
)
async def get_me(
        current_user: CurrentUser
):
    return ResponseSchema(data=current_user)


@router.post(
    "/refresh",
    response_model=ResponseSchema[Token],
    summary=auth_doc.REFRESH_SUMMARY,
    description=auth_doc.REFRESH_DESC,
    responses=auth_doc.REFRESH_RESPONSES,
)
async def refresh_token(
    data: RefreshTokenInput,
    service: AuthServiceDep
):
    token_data = await service.refresh_token(data)
    return ResponseSchema(data=token_data)