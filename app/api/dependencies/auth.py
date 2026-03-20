# app/api/dependencies/auth.py
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies.services import AuthServiceDep
from app.core.constants import RoleName
from app.core.exceptions.types import AccessDeniedError

if TYPE_CHECKING:
    from app.models.user import User

bearer_scheme = HTTPBearer()
TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]


async def get_current_user(credentials: TokenDep, service: AuthServiceDep) -> User:
    token = credentials.credentials
    return await service.get_current_user(token)


CurrentUser = Annotated["User", Depends(get_current_user)]


async def get_current_superuser(
    current_user: User = Depends(get_current_user),
) -> User:
    """驗證是否為超級管理員"""
    if not current_user.role or current_user.role.name != RoleName.ADMIN.value:
        raise AccessDeniedError(message="權限不足：需要管理員權限")
    return current_user


CurrentSuperUser = Annotated["User", Depends(get_current_superuser)]
