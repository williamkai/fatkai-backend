# app/api/dependencies/auth.py
from typing import Annotated, TYPE_CHECKING
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from app.api.dependencies.services import AuthServiceDep

if TYPE_CHECKING:
    from app.models.user import User

bearer_scheme = HTTPBearer()
TokenDep = Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]

async def get_current_user(
    credentials: TokenDep,
    service: AuthServiceDep
) -> "User":
    token = credentials.credentials
    return await service.get_current_user(token)

# 這是 API 最常用的依賴之一
CurrentUser = Annotated["User", Depends(get_current_user)]