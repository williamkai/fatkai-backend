# app/api/dependencies/auth.py
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies.services import AuthServiceDep
from app.core.exceptions.types import AccessDeniedError
from app.services.auth_service import TokenUser  # 改這裡

bearer_scheme = HTTPBearer()
TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]


async def get_current_user(credentials: TokenDep, service: AuthServiceDep) -> TokenUser:
    token = credentials.credentials
    return await service.get_current_user(token)


CurrentUser = Annotated[TokenUser, Depends(get_current_user)]


async def get_current_superuser(current_user: CurrentUser) -> TokenUser:
    if not current_user.is_admin:
        raise AccessDeniedError(message="權限不足：需要管理員權限")
    return current_user


CurrentSuperUser = Annotated[TokenUser, Depends(get_current_superuser)]
